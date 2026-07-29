# Plano técnico e status: StatsBomb multi-edição

## Fluxo

```text
StatsBomb open data (statsbombpy, público, sem chave)
 -> src/statsbomb/extract.py -> bronze parquet (data/bronze/statsbomb/world_cup/{year}/)
    (matches, events, lineups, frames_360 quando disponível — rollback point,
    nunca mutado por etapas seguintes)
 -> src/statsbomb/silver.py -> silver parquet por edição
    (data/silver/world_cup/{matches,lineups,events,shots,players}/edition_year={year}.parquet)
 -> src/statsbomb/serving.py:build_gold_substrate() (em memória, ids ainda da StatsBomb)
 -> identity.resolve_identity_from_build(cur, year, build, source="statsbomb")
    (lookup-or-create em core.*, carimba *_internal_id/match_key in-place —
    mesmo core.external_ids da TheStatsAPI, resolvido por source separado)
 -> GoldServingRepository.replace_year(build, source="statsbomb")
    (staging + swap em gold.*, SEM api_payload_rows_factory — api_payloads
    fica vazio pra essas edições, de propósito)
 -> webapp/data_service.py: _gold_cutover_active(year) fica False (sem
    api_payloads) -> cai no caminho de frames genérico, agora também lendo
    Postgres via _gold_substrate_frame() (não só parquet)
 -> FastAPI serve normalmente, frontend aplica skin/selo por edição
```

## Ordem de execução (todas as etapas concluídas)

1. **`src/gold_schema.py`** extraído de `src/thestatsapi/serving.py` —
   `GOLD_TABLES`/`SCHEMA_STATEMENTS`/`TABLE_COLUMNS`/`GoldServingBuild`/
   `GoldServingRepository`/`gold_schema_sql`/`database_url_from_env` (tudo
   agnóstico de fonte). `thestatsapi.serving` passou a importar daqui.
   Validado: `tests/test_gold_serving.py` (2026) sem alteração de
   comportamento, rebuild real do Postgres com as mesmas contagens de antes.

2. **`src/identity.py`** movido de `src/thestatsapi/identity.py`,
   generalizado: `resolve_identity_from_build(cur, year, build, *, source,
   schedule_csv=None)` — `source` obrigatório por keyword em vez de
   `SOURCE = "thestatsapi"` fixo no módulo. `_default_schedule_csv(year)`
   generaliza o nome do arquivo (`docs/world_cup_{year}_official_schedule
   .csv`) pra qualquer edição, não só 2026.

3. **`kit_pallete/` reorganizado por edição**: `kit_pallete/2026/*.md`
   (movido), `kit_pallete/{2019,2022,2023}/.gitkeep` (prontos pra receber
   dados de cor de camisa depois — vazios por enquanto, `kits_for()` cai no
   fallback gracioso de sempre). `webapp/kit_colors.py`: `load_kit_colors`/
   `kits_for` ganharam `edition_year` como primeiro parâmetro.

4. **`src/statsbomb/` (pacote novo)**:
   - `config.py`: `StatsBombSeason(edition_year, competition_id, season_id)`
     — 10 temporadas (`MEN_WORLD_CUP=43`: 2022/2018/1990/1986/1974/1970/
     1962/1958; `WOMEN_WORLD_CUP=72`: 2023/2019).
   - `extract.py`: substitui `extract_statsbomb_world_cup.py`, mesma lib
     `statsbombpy`, mesmos caminhos de bronze.
   - `silver.py`: substitui `build_silver_world_cup.py` + `silver_players
     .py`, corrige o bug do `ast` faltando, adiciona `build_silver_lineups`
     (preserva o array `positions` bruto, necessário pro cálculo de
     minutos jogados).
   - `serving.py`: peça central — mapeia o silver da StatsBomb pro mesmo
     formato de substrato (`TABLE_COLUMNS`) que a TheStatsAPI usa. Minutos
     jogados vêm da soma dos intervalos `from`/`to` de `positions` (usando
     o último minuto de evento da partida quando o `to` do último trecho é
     `None` — jogador que terminou em campo); gols/assistências/xG por
     jogador vêm de `match_shots` + `pass_goal_assist`; `teams_agg`/
     `standings` agregam por time ao longo de toda a campanha (grupo +
     mata-mata), com `group_name` só atualizado por jogos de fase de
     grupos (ver bug #4 do spec.md). `api_payloads` fica vazio
     deliberadamente (ver achado #1 do spec.md).
   - `validate.py`: substitui `validate_world_cup_data.py`/`validate.py`
     (duplicatas), reporta disponibilidade bronze/silver por edição E
     roda uma checagem de consistência no Postgres (contagens por edição,
     órfãos em `match_players`/`match_shots`, `match_key` duplicado) —
     mesmas checagens usadas pra validar a migração `internal-ids`.

5. **Calendário oficial por edição** (`docs/world_cup_{2019,2022,2023}
   _official_schedule.csv`): gerado a partir do próprio `matches.parquet`
   já extraído (data/estádio/times reais da StatsBomb — garante casamento
   exato no join de `identity.py`), ordenado cronologicamente (= numeração
   oficial FIFA), com o conjunto de 52/64/64 partidas cross-checado contra
   rsssf.org antes de gerar. `year` é uma coluna explícita no CSV (sem ela,
   `_load_official_schedule` assume 2026 por padrão).

6. **`webapp/gold_payloads.py`**: `GoldPayloadRepository` ganhou 3 métodos
   novos, reaproveitando o mesmo pool de conexão pooled/com timeout curto
   já usado pelo caminho 2026:
   - `substrate_rows(year, table)` — `SELECT * FROM gold.<table> WHERE
     edition_year = %s`, usado pelos frames genéricos do `DataService`.
   - `has_payloads(year)` — se `gold.api_payloads` tem alguma linha pra
     esse ano (liga o caminho rápido).
   - `known_editions()` — `SELECT edition_year, summary FROM gold.edition_
     summary`, usado por `catalog.py` pra descobrir edições Postgres-only
     (2019/2023, que não têm nenhum parquet antigo).

7. **`webapp/data_service.py`**:
   - `_gold_cutover_active(year)` generalizado: consulta `has_payloads`
     dinamicamente (com cache por processo) em vez de `year == 2026` fixo.
     `getattr(..., "has_payloads", None)` preserva compatibilidade com
     fakes de teste que só implementam `get_payload`.
   - `matches_frame`/`teams_frame`/`players_frame`/`shots()` passaram a
     tentar o Postgres (`_gold_substrate_frame`, com rename de colunas pro
     formato antigo: `home_team_name`→`home_team`, `stage`→
     `competition_stage`, `venue_name`→`stadium`, `goals_for`→`goals`)
     antes do parquet legado — **gated em `self.gold_enabled`**, mesma
     guarda que o caminho 2026 já usava, pra isolar `tmp_path` de testes do
     Postgres real (bug real, achado rodando a suite: sem essa guarda os
     testes de `test_web_api.py` que fabricam um 2022 parquet minúsculo
     viam os dados REAIS de produção vazando pelo pool).
   - `competition()` também busca `gold.standings` quando o parquet antigo
     de grupos está vazio.
   - `EXPECTED_MATCHES`/`KNOWN_CHAMPIONS` ganharam entradas pra 2019/2023
     (2022 já existia).

8. **`webapp/catalog.py`**: `discover_editions`/`edition_catalog` ganharam
   um parâmetro `gold_payloads` opcional — soma os anos de `known_editions()`
   ao conjunto descoberto por parquet, e cada edição carrega
   `competition_label` (lido do `summary` JSONB de `gold.edition_summary`,
   default `"Copa do Mundo"` quando ausente).

9. **Frontend**:
   - `index.html`: `disabled`/tooltip removidos do `#edition-select`
     (`renderCatalog()` já populava as `<option>` dinamicamente — só
     nunca tirava o atributo). Novo `<span id="competition-badge">`.
   - `app.js`: `setSkin()` ganhou `styledEditions = {2019,2022,2023,2026}`;
     `renderCatalog()` popula o selo de competição (só aparece quando
     "Copa do Mundo Feminina", pra não poluir a maioria masculina) e troca
     o crédito do rodapé pra atribuição StatsBomb quando `edition.source
     === "StatsBomb"`; página Sobre ganhou um parágrafo explicando a
     origem StatsBomb dessas 3 edições e por que métricas exclusivas da
     TheStatsAPI (rating, impacto, radar) não aparecem nelas.
   - `styles.css`: paleta por edição (2019 petróleo/dourado, 2022
     grená/dourado, 2023 coral/teal) + gradiente leve no cabeçalho — escopo
     deliberadamente mais enxuto que o skin 2026 (~15 linhas por edição vs
     ~1500), mais um `.competition-badge`.

10. **Makefile**: `statsbomb-extract`/`statsbomb-silver`/`statsbomb-serving`/
    `statsbomb-validate`/`statsbomb-pipeline` (todos aceitam `YEAR=`),
    substituindo os alvos antigos (`extract`/`silver`/`gold`/`validate`/
    `pipeline`/`player_offensive`/`dim_player`). `tournament_structure`
    mantido intocado (não tem relação com StatsBomb).

11. **Scripts antigos removidos**: `src/extract_statsbomb_world_cup.py`,
    `src/build_silver_world_cup.py`, `src/build_gold_world_cup.py`,
    `src/build_gold_player_offensive.py`, `src/silver_players.py`,
    `src/validate_world_cup_data.py`, `src/validate.py`, `src/config.py`
    (usado só por esses scripts). `src/build_gold_tournament_structure.py`
    **não** foi tocado (sem relação, stub pré-TheStatsAPI).

12. **Execução real**: `make statsbomb-pipeline` rodado pra 2019, 2022 e
    2023 contra o Postgres do ambiente local — ver contagens finais na
    seção seguinte.

## Estado final (dados reais no Postgres local)

| edição | matches | match_players | match_shots | teams | standings | sem match_key |
|---|---|---|---|---|---|---|
| 2019 | 52 | 2360 | 1314 | 24 | 24 (6 grupos × 4) | 2 |
| 2022 | 64 | 3244 | 1494 | 32 | 32 (8 grupos × 4) | 0 |
| 2023 | 64 | 2920 | 1678 | 32 | 32 (8 grupos × 4) | 0 |

## Fora de escopo (confirmado)

API pública (`/v1`, branch `api`); unificação de entidade cross-source;
tingimento de kit por partida nas edições históricas (estrutura pronta,
dado não); migrar as 7 edições antigas (1958-2018) pro Postgres ou
estilizá-las; réplica de `api_payloads`/radar/percentis/narrativa pra
StatsBomb (ver achado #1 do spec.md).
