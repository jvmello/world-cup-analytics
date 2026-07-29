# Spec: StatsBomb multi-edição (2019, 2022, 2023) com identidade visual própria

## Problema

O app era essencialmente mono-edição: 2026 (TheStatsAPI, Postgres `gold`)
tinha toda a profundidade de produto; qualquer outro ano caía num skin
genérico `"history"`. Um pipeline StatsBomb antigo (`src/extract_statsbomb_
world_cup.py` + `build_silver_world_cup.py` + `build_gold_world_cup.py`,
puro parquet, sem Postgres) já servia 8 edições masculinas (1958-2018, 2022),
mas faltavam 2019 e 2023 (Copa do Mundo **Feminina** — StatsBomb
`competition_id=72`, um namespace inteiramente diferente do masculino
`competition_id=43`) e nenhuma das 8 tinha identidade visual real (o skin do
2022 era uma única regra CSS trocando a cor de destaque).

`specs/018-internal-ids/` já havia desenhado `core.external_ids` citando
"StatsBomb — Copas 2019, 2022, 2023" como a segunda fonte que motivou toda a
arquitetura de identidade — este spec é essa segunda fonte sendo
efetivamente ligada.

## Objetivo

- Reescrever o pipeline StatsBomb como pacote `src/statsbomb/` (bronze/silver
  em parquet, gold no MESMO Postgres `gold`/`core` schema que a TheStatsAPI
  usa — não um pipeline paralelo só-parquet).
- Ingerir de verdade 2019 (França, feminina), 2022 (Catar, masculina) e 2023
  (Austrália/Nova Zelândia, feminina), mantendo o bronze bruto em disco para
  rollback.
- Dar identidade visual própria a essas 3 edições (paleta + selo de
  competição + tratamento de cabeçalho), reabilitar o seletor de edição
  (antes `disabled` no HTML, com 2026 continuando como default).
- Deixar as 7 edições masculinas antigas (1958-2018) exatamente como
  estavam — sem trabalho de design dedicado nesta rodada.
- Fora de escopo: API pública (`/v1`, branch `api`); unificação de entidade
  cross-source (mesma seleção/jogador com `internal_id` único entre
  StatsBomb e TheStatsAPI); tracking 360° (extraído quando disponível, mas
  nenhuma tela nova o consome).

## Achados que mudaram o plano original

1. **`gold.api_payloads` não vale a pena replicar para StatsBomb.**
   `DataService` já tinha DOIS caminhos de leitura: o rápido (`gold.
   api_payloads`, JSON pré-computado, hoje só 2026) e um genérico baseado em
   frames (`matches_frame`/`teams_frame`/`players_frame`/`shots()`, lido de
   parquet, já usado pelas 8 edições StatsBomb antigas). Replicar o formato
   rico de payload do 2026 (radar, percentis, narrativa) exigiria
   redesenhar do zero toda a camada analítica da TheStatsAPI para dados de
   evento crus. Em vez disso, o substrato StatsBomb popula `gold.matches`/
   `match_players`/`match_shots`/`players_agg`/`teams_agg`/`standings`/
   `edition_summary` normalmente, mas `api_payloads` fica vazio — e o
   caminho genérico de `DataService` foi estendido para ler do Postgres
   (`_gold_substrate_frame`, com rename de colunas pro formato antigo)
   além do parquet, reaproveitando 100% da lógica de agregação/ranking já
   comprovada nas 8 edições antigas. `_gold_cutover_active(year)` virou
   dinâmico (checa se `gold.api_payloads` tem linhas pra aquele ano) em vez
   de fixo em `year == 2026` — StatsBomb nunca ativa esse caminho.

2. **Bug real herdado**: `build_silver_world_cup.py` chamava
   `ast.literal_eval` sem nunca importar `ast` — um `NameError` na primeira
   vez que uma coluna tipo `location` chegasse como string em vez de lista
   já desserializada. Nunca disparou historicamente porque só processava
   dados onde o pandas já tinha desserializado essas colunas. Corrigido em
   `src/statsbomb/silver.py` (import correto + teste de regressão).

3. **`src/validate.py` e `src/validate_world_cup_data.py` eram duplicatas
   byte-a-byte** — substituídos por um único `src/statsbomb/validate.py`.

4. **Duas fontes reais de bug de dado, achadas rodando a ingestão de
   verdade** (não hipotéticas — apareceram nos dados de 2023):
   - `pd.NA`/`float('nan')` é *truthy* em Python — `row.get("home_team_
     group") or row.get("away_team_group")` mantinha o NaN em vez de cair
     pro fallback, e ele acabava serializado como a string literal `"nan"`
     em `gold.standings.group_name`. Corrigido com um helper `_clean()`
     baseado em `pd.notna`.
   - Um jogo de mata-mata processado (por ordem arbitrária de linha, não
     cronológica) *antes* dos jogos de fase de grupos de um time
     sobrescrevia o grupo real desse time pelo grupo do adversário do
     mata-mata (`build_teams_agg_rows` aplicava o `group_name` do confronto
     a ambos os lados, mas só fase de grupos garante que os dois lados
     compartilham grupo). Descoberto porque Noruega e Inglaterra apareciam
     no Grupo C de 2023 em vez de A/D. Corrigido: só um jogo com
     `stage == "Group Stage"` atualiza o `group_name` de um time.
   - `webapp/thestatsapi_service.json_safe` (importado por `gold_schema.py`
     e usado por ambos os pipelines) não tratava NaN/Timestamp — só
     recursava dict/list e devolvia o resto como estava. Nunca disparou
     antes porque o substrato da TheStatsAPI não carregava NaN cru pra
     dentro de campos JSONB. Alinhado com a versão mais robusta já existente
     em `webapp/data_service.json_safe`.

5. **Calendário oficial FIFA por edição**: `identity.py`'s `_stamp_match_
   keys` precisa de um CSV de referência (`docs/world_cup_{ano}_official_
   schedule.csv`) para derivar `match_key`. Não existia para 2019/2022/2023.
   Fontes: lista completa de partidas cruzada contra rsssf.org (2022:
   `rsssf.org/tables/2022f.html`; 2019: `rsssf.org/tablesw/wwc2019f.html`;
   2023: `rsssf.org/tablesw/wwc2023f.html`) para confirmar as 52/64/64
   partidas e datas/confrontos — depois o CSV em si foi gerado a partir do
   próprio `matches.parquet` já extraído da StatsBomb (mesma data/estádio/
   times que `identity.py` vai casar, ordenado cronologicamente = numeração
   oficial FIFA, que sempre segue ordem de mando de jogo). Resultado: 116 de
   180 partidas resolvidas por venue+data exato; 2022 e 2023 resolveram
   100% (64/64); 2019 resolveu 50/52 (2 ambíguas, sem match_key — aceitável,
   degrada graciosamente).

6. **Bug silencioso mais sério, achado só ao conferir valores agregados reais
   (não por forma/contagem de linhas)**: todo jogador de todas as 3 edições
   aparecia com `goals`/`shots`/`xg` zerados em `gold.players_agg`/
   `match_players`, apesar de `gold.match_shots` estar correto — Alex Morgan
   (5 gols contra a Tailândia em 2019) e Messi/Mbappé (artilheiros de 2022)
   apareciam com tudo zerado. Duas causas empilhadas: (a) `player_id` volta como
   `float64` de `shots`/`events` (algumas linhas não têm jogador, promovendo
   a coluna inteira) mas como `int64` de `lineups` — `str(player_id)` sem
   normalizar produzia `"15623.0"` de um lado e `"15623"` do outro, uma
   chave que nunca batia; (b) mesmo depois de corrigir isso, `match_id`
   ainda vinha errado quando lido de um resultado de `groupby().agg()`
   (`grouped.iterrows()`) — `DataFrame.iterrows()` promove a linha inteira
   pro dtype comum quando as colunas se misturam (`match_id` int64 +
   `xg`/`goals` float64 na mesma linha vira tudo `float64`), então
   `row["match_id"]` saía `22943.0`. As chaves de junção (`(match_id,
   player_id)`) precisaram de `str(int(...))` dos dois lados. Confirmado
   corrigido rodando de novo contra os dados reais: Alex Morgan volta com 6
   gols/2 assistências em 2019 (recorde real), artilheiros de 2022/2023
   batem com os resultados históricos conhecidos.
7. **2023 não tem grupo nas colunas brutas da StatsBomb**
   (`home_team_group`/`away_team_group` existem mas são NaN em toda
   linha) — ao contrário de 2019/2022. Corrigido com um mapa estático
   time→grupo pras 32 seleções de 2023, extraído do mesmo levantamento
   rsssf.org acima (dado real, não inventado).

## Design

Ver `plan.md` para o fluxo completo e o estado de cada etapa.

## Testes

`tests/test_statsbomb_pipeline.py`: cobertura de `config.py` (temporadas
certas, masculina vs feminina), regressão do bug do `ast` faltando,
regressão do bug NaN-truthy em `group_name`, regressão do bug de grupo
corrompido por mata-mata processado fora de ordem, forma do substrato
produzido por `build_gold_substrate`, e integridade dos 3 CSVs de calendário
oficial. `tests/test_gold_serving.py` (2026, preexistente) continua
passando sem alteração — regressão direta de que a extração de
`src/gold_schema.py` não quebrou o caminho da TheStatsAPI. Suite completa:
158 passed, 2 skipped.

## Verificação feita

- `make statsbomb-pipeline YEAR=2019/2022/2023` rodado de verdade contra o
  Postgres local: `gold.matches`/`match_players`/`match_shots`/
  `players_agg`/`teams_agg`/`standings`/`edition_summary` populados pras 3
  edições, sem órfãos, sem `match_key` duplicado (`statsbomb.validate`).
- `/api/editions` retornando 2019/2022/2023 com `competition_label` correto
  vindo do Postgres.
- Browser (via curl nos endpoints reais): overview/competition/matches/
  teams/players/shots das 3 edições respondendo com dados reais; grupos de
  2023 com 4 times cada (A-H); seletor de edição sem `disabled`; skins
  2019/2022/2023 aplicando paleta e selo de competição distintos;
  atribuição StatsBomb visível no rodapé e na página Sobre para essas
  edições.

## Atualização 2026-07-29: paridade visual entre edições + limpeza de nomes

Pedido do usuário: todas as edições devem mostrar as mesmas telas/gráficos
que 2026 (não uma versão simplificada), sem tentar replicar métricas que a
StatsBomb não tem (rating, impacto na partida, radar por posição — decisão
confirmada com o usuário, não presumida). Também: tirar "Women's" dos nomes
de seleção feminina, traduzir seleções novas, e expor um flag de gênero por
edição (dado só, sem UI de filtro ainda).

- **Home unificada**: `renderArchiveOverview` (app.js) removido;
  `renderOverview` (antes só 2026) virou o único template, usado por toda
  edição. `DataService.overview()` (caminho genérico) ganhou `leaders.
  players.{goals,xg,assists}`, `leaders.teams.{xg,xg_difference,goals_for,
  xga}` (reaproveitando `_rank()`, já usado por `highlights`) e
  `knockout_summary.rounds` (novo — agrupa partidas de mata-mata por fase,
  sem precisar resolver placeholder de vaga já que toda partida histórica
  tem os dois lados definidos). "Pulso da Copa" (agenda ao vivo/próxima
  fase) não foi removido do frontend — simplesmente não recebe dado de
  nenhuma edição finalizada e o próprio `homePulse()` já retorna `null`
  nesse caso; mantido pronto pra uma futura edição em andamento.
- **Achado real, não assumido**: a Final de 2026 (Espanha x Argentina)
  segue `status: scheduled` sem placar tanto no Postgres quanto na própria
  TheStatsAPI (confirmado rodando `make thestatsapi-sync` de verdade,
  com autorização do usuário antes de gastar a chamada paga) — não é
  staleness do pipeline, a fonte em si ainda não publicou o resultado.
  Por isso 2026 legitimamente continua mostrando "Pulso da Copa" com a
  Final como próximo confronto — é o retrato fiel do dado disponível, não
  um bug.
- **Limpeza de nomes** (`src/statsbomb/silver.py:_clean_team_name`,
  regex `\s*Women's$|\s+W$` + alias `Korea Republic→South Korea`,
  `China PR→China`, `Republic of Ireland→Ireland`): aplicada em toda coluna
  de nome de time nas 4 tabelas silver (matches/lineups/events/shots).
  `docs/world_cup_{2019,2022,2023}_official_schedule.csv` regenerados com
  nomes limpos (mantém consistência com o join de `identity.py`); gold
  reconstruído nas 3 edições. `KNOWN_CHAMPIONS` (data_service.py) corrigido
  (tinha "United States Women's"/"Spain Women's" hardcoded).
  `webapp/static/app.js`'s `countryMeta` ganhou 10 seleções que só aparecem
  nessas edições (sem flag SVG própria — cai no fallback de sigla).
- **Flag de gênero**: `StatsBombSeason.gender` (`men`/`women`), propagado
  via `gold.edition_summary.summary` até `/api/editions[].gender`. Sem
  filtro/separação no seletor de edição ainda — decisão explícita do
  usuário, adiada até o acervo histórico cobrir os dois gêneros em mais
  edições.
- **Bug real corrigido durante o trabalho**: o alias `goals_for`→`goals`
  em `_rename_gold_teams` (adicionado na sessão anterior pra compatibilizar
  com `teams()`/`players()`) quebrava silenciosamente o novo `leaders.
  teams.goals_for` do overview, porque a coluna `goals_for` deixava de
  existir depois do rename. Trocado de rename pra alias (mantém as duas
  colunas), já que o overview de 2026 usa literalmente `goals_for` como
  nome de campo no seu payload pré-computado.
- Fora de escopo, confirmado com o usuário: réplica de rating/impact
  score/radar-com-benchmark pra StatsBomb; `discoveries`
  (`homeDiscoveryLab`) não generalizado — específico demais da TheStatsAPI,
  segue vazio/oculto pras 3 edições novas.
