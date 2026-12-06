# Dicionário de dados — StatsBomb

Fonte: StatsBomb Open Data (`github.com/statsbomb/open-data`, acesso via
`statsbombpy`). Edições cobertas: 1958, 1962, 1970, 1974, 1986, 1990, 2018,
2022 (masculino) e 2019, 2023 (feminino) — todas *exceto* 2026, que continua
exclusivamente TheStatsAPI. Complementa
[`thestatsapi_data_dictionary.md`](thestatsapi_data_dictionary.md) (bronze
2026) e [`statsbomb_catalog.md`](statsbomb_catalog.md) (cobertura de
competições e licença — **leia a licença antes de qualquer decisão de
produto**: uso não-comercial, atribuição com logo obrigatória).

Este documento cobre as três camadas do pipeline StatsBomb deste projeto —
`src/statsbomb/extract.py` (bronze), `src/statsbomb/silver.py` (silver) e
`src/statsbomb/serving.py` (gold, Postgres) — com foco na camada gold, que é
o que `webapp/data_service.py` efetivamente lê e serve pela API. Catálogo
tabular campo a campo da camada gold está em
[`statsbomb_data_dictionary.csv`](statsbomb_data_dictionary.csv).

## Por que "parece muito melhor" que a TheStatsAPI

Não é melhor em cobertura (24 competições distintas vs. 149 da TheStatsAPI,
temporadas avulsas não-contínuas) — é **muito mais fundo por partida**: a
TheStatsAPI dá estatística já agregada por jogador e um mapa de chutes.
StatsBomb dá o **stream de evento completo**: cada passe, condução, pressão,
disputa e recuperação, cada um com coordenada de origem (e, para
passes/conduções, de destino). É esse grão que sustenta tudo que este
projeto construiu em cima dela e que a TheStatsAPI não tem como oferecer sem
os dados brutos equivalentes: mapa de passes real, mapa de pressão,
progressão de bola, PPDA, xA derivado de assistência real, e um radar por
partida (não só por edição).

## Camada Bronze — `data/bronze/statsbomb/world_cup/<edition_year>/`

Extraída por `python -m statsbomb.extract` (`statsbombpy`, sem chave, dado
público). Não normaliza nada — é o parquet cru, ponto de rollback do
pipeline (silver/gold sempre podem ser reconstruídos daqui sem tocar a
StatsBomb de novo).

```text
data/bronze/statsbomb/world_cup/<edition_year>/
  matches.parquet      # uma partida por linha
  events.parquet       # um evento por linha — todo o jogo, não só chutes
  lineups.parquet      # uma linha por jogador de cada elenco (2 times/partida)
  frames_360.parquet   # só nas ~12/80 temporadas com rastreamento 360 (ver statsbomb_catalog.md)
```

`events.parquet` é o arquivo denso: StatsBomb registra ~1.500-2.000 eventos
por partida (passe, condução, pressão, disputa, recuperação, chute, cartão,
substituição, evento tático...), cada linha com dezenas de colunas
condicionais ao `type` do evento (ex.: `pass_end_location`/`pass_outcome`
só em eventos `Pass`; `duel_type`/`duel_outcome` só em `Duel`). O projeto
não achata isso em silver — cada `build_silver_*` seleciona só as colunas
que realmente alimentam alguma métrica gold (ver seção seguinte).

`frames_360.parquet`, quando existe, tem uma "foto" da posição de todos os
jogadores visíveis por evento (freeze-frame) — **não usado por este
pipeline hoje** (extraído e guardado, mas `silver.py`/`serving.py` não leem
`frames_360`; nenhuma métrica gold depende dele ainda).

## Camada Silver — `data/silver/world_cup/<table>/edition_year=<year>.parquet`

Construída por `python -m statsbomb.silver` (**sempre depois de qualquer
mudança em `silver.py`** — ele lê o parquet bronze já existente, não refaz a
extração; e `python -m statsbomb.serving` por sua vez lê o parquet silver já
existente, não refaz o silver — mudar `silver.py` sem rodar os dois comandos
em sequência faz a coluna nova voltar como nula/zero silenciosamente).

Cinco tabelas, uma função por tabela em `src/statsbomb/silver.py`:

| Tabela | De onde | O que faz além de selecionar colunas |
|---|---|---|
| `matches` | `matches.parquet` | Normaliza nome de seleção feminina (remove sufixo `" Women's"`/`" W"`, aplica alias tipo `Korea Republic → South Korea`) para casar com o nome usado nas edições masculinas. |
| `lineups` | `lineups.parquet` | Mesma normalização de nome de time. |
| `players` | `lineups.parquet` | Um jogador por (edição, time); resolve `player_display_name` = apelido (`player_nickname`) quando existe, senão nome completo. |
| `events` | `events.parquet` | Achata `location`/`pass_end_location`/`carry_end_location` (listas `[x, y]`) em colunas `x`/`y`/`pass_end_x`/`pass_end_y`/`carry_end_x`/`carry_end_y`; mantém ~25 colunas condicionais (ver abaixo) que iam para o lixo na reescrita anterior deste pipeline. |
| `shots` | `events.parquet` filtrado em `type == "Shot"` | Idem `location`; classifica `is_goal`/`is_on_target`/`is_penalty`; achata `shot_end_location` (`[x, y]` ou `[x, y, z]`) em `shot_end_y`/`shot_end_z` (posição no gol — só significativo quando o chute chega na linha do gol). |

Colunas de `events` mantidas em silver (além de `x`/`y`/`event_type`/
`team`/`player`/`minute`/`period`): `pass_goal_assist`, `pass_shot_assist`,
`pass_assisted_shot_id` (join para xA — ver glossário), `pass_recipient_id`/
`_name`, `pass_length`, `pass_outcome`, `pass_cross`, `pass_end_x`/`_y`,
`under_pressure`, `counterpress`, `duel_type`, `duel_outcome`,
`dribble_outcome`, `ball_recovery_offensive`, `ball_recovery_recovery_failure`,
`interception_outcome`, `goalkeeper_type`, `goalkeeper_outcome`,
`foul_committed_card`, `bad_behaviour_card`, `substitution_replacement_id`,
`carry_end_x`/`_y`, `tactics`.

## Camada Gold — Postgres `gold.*`

Construída por `python -m statsbomb.serving` (schema compartilhado com
TheStatsAPI em `src/gold_schema.py` — mesmas 9 tabelas, `CREATE TABLE IF NOT
EXISTS` só cria; alterar uma tabela existente exige migração manual em
`docker/postgres/migrations/`). `webapp/data_service.py` lê essas tabelas
direto (sem JSON pré-computado — StatsBomb não tem `gold.api_payloads`,
sempre cai no caminho "genérico" calculado em tempo de leitura).

### `gold.matches` — uma linha por partida

| Campo | Significado |
|---|---|
| `stage`, `group_name` | Fase e grupo. `group_name` tem fallback hardcoded pra 2023 Feminina (StatsBomb não populou `home_team_group`/`away_team_group` nela — grupos vieram de rsssf.org, cross-checados manualmente). |
| `home_score`/`away_score` | Placar final (tempo normal + prorrogação). `penalty_home_score`/`penalty_away_score` **sempre nulos** — StatsBomb não expõe placar de pênaltis como campo estruturado neste pipeline. |
| `home_xg`/`away_xg`, `home_shots`/`away_shots` | Soma de `statsbomb_xg`/contagem de eventos `Shot`, por time. |
| `home_high_turnovers`/`away_high_turnovers` | Recuperação de posse (`Interception`/`Duel`/`Block`/`Ball Recovery`) com `x >= 80` (terço final de ataque, StatsBomb sempre grava `x` a partir do time que fez a ação — ver nota de orientação de eixo abaixo). |
| `home_passes_under_pressure`/`away_passes_under_pressure` (+ `_completed`) | Passes com `under_pressure` verdadeiro; completo = `pass_outcome` nulo. |
| `home_ppda`/`away_ppda` | PPDA ("passes allowed per defensive action") — ver glossário. |
| `detail` (JSONB) | `home_kit`/`away_kit` (cores), `stadium_country`, `source: "statsbomb"`. |

**Não existe**: posse de bola, faltas, cartões, escanteios em nível de
partida (StatsBomb tem os eventos brutos — `foul_committed_card` por
exemplo — mas este pipeline não os agrega ainda).

### `gold.match_players` — uma linha por (partida, jogador), `scope="match"`

O jogador precisa constar no `lineups.parquet` da partida (titular ou
reserva usada) para existir aqui — sem elenco, sem linha.

| Campo | Significado |
|---|---|
| `minutes_played` | Somado a partir dos intervalos `positions[].from`/`.to` do lineup (StatsBomb registra "estints" de posição, não simplesmente 90 menos tempo fora); substituído fica com o intervalo até a saída. |
| `position` | Rótulo StatsBomb bruto da primeira posição jogada (ex. `"Right Center Back"`), **não** a posição resolvida. |
| `resolved_position` | Tradução de `position` para o vocabulário em português do produto (`Zagueiro`, `Volante`, etc. — ver `_STATSBOMB_POSITION_TO_ROLE`). Mais confiável que a inferência estatística usada pra TheStatsAPI, porque vem do dado bruto, não de heurística sobre G/D/M/F. |
| `benchmark_position` | **Sempre nulo neste escopo** — só calculado em `players_agg` (radar precisa da referência de edição inteira, não faz sentido por partida). |
| `goals`, `assists`, `shots`, `xg` | De `events`/`shots` filtrados por jogador+partida. `assists` conta `pass_goal_assist`, não é o mesmo cálculo de `xa`. |
| `xa` | xG do chute que uma assistência do jogador (`pass_shot_assist`) gerou — ver glossário. Antes documentado como não-derivável; **é derivável** (redescoberto nesta rodada de trabalho). |
| `passes`/`accurate_passes`/`key_passes`/`duels_won`/`successful_dribbles`/`tackles`/`interceptions`/`clearances`/`recoveries`/`saves`/`pressures`/`counterpressures` | Contagens por-jogo do stream de eventos — ver glossário para a definição exata de cada um (nenhum é "estatística oficial", é leitura editorial do próprio evento StatsBomb, mesmo tipo de ressalva que já vale pro xG). |
| `progressive_passes`/`progressive_carries`/`progressive_distance` | Passes/conduções que avançam >=10 unidades StatsBomb rumo ao gol ou cruzam pro terço final; distância soma o ganho combinado de ambos. |
| `pressured_passes`/`pressured_pass_accuracy` | Passes com `under_pressure`; precisão = completos / total, em %. |
| `total_long_balls`/`accurate_long_balls`/`long_pass_accuracy` | Passes com `pass_length >= 30`; mesma lógica de precisão. |
| `rating`, `impact_score` | **Sempre nulos** — decisão de produto, não lacuna de dado: rating/impacto ficam exclusivos do 2026/TheStatsAPI. |
| `stats.jersey_number`, `stats.player_nickname` | Só isso vai dentro do JSONB `stats` aqui — colunas não declaradas em `TABLE_COLUMNS` são descartadas silenciosamente no insert, então tudo que não é coluna top-level precisa passar por `stats`/`payload`/`detail`. |

**Não existe neste escopo**: `formation`, `big_chances_created`,
`final_third_pressures`, `pressures_faced`, `aerial_won` (confirmado não
derivável — `duel_outcome` nunca é preenchido pra `duel_type == "Aerial
Lost"` nos dados reais), `touches`, `save_percentage`.

### `gold.match_shots` — uma linha por chute

| Campo | Significado |
|---|---|
| `xg` | `statsbomb_xg` do evento `Shot` — modelo próprio da StatsBomb, não recalculado por este projeto. |
| `is_on_target` | `shot_outcome` em `{Goal, Saved, Saved to Post}`. |
| `is_penalty` | `shot_type == "Penalty"` — cobre pênalti em jogo **e** cobrança de disputa por pênaltis (StatsBomb usa o mesmo `shot_type` pros dois casos). |
| `payload.shot_end_y`/`shot_end_z` | Posição no gol (altura/lateral) — só significativo quando o chute chega na linha do gol; alimenta o diagrama de pênaltis. |
| `payload.period` | Período do chute (`1`/`2` tempo normal, `3`/`4` prorrogação, `5` disputa por pênaltis) — permite filtrar "Visão geral" por período. |
| `payload.has_360` | Se a edição/partida tem dado de rastreamento 360 disponível (informativo, não usado em cálculo). |

### `gold.match_events` — uma linha por evento "de interesse"

A única tabela gold com granularidade de evento real (não agregado) —
~1.500-2.500 linhas por partida. Tipos incluídos: `Pass`, `Carry`,
`Pressure`, `Ball Recovery`, `Duel`, `Interception`, `Block`, `Clearance`
(chutes ficam de fora, já têm `match_shots`).

| Campo | Significado |
|---|---|
| `completed` | Significa coisas diferentes por `event_type`: `Pass` → `pass_outcome` nulo; `Duel`/`Interception` → texto de resultado contém "won"/"success"; `Ball Recovery` → não marcada como falha; `Carry`/`Block`/`Clearance` → sempre `true` (StatsBomb não marca resultado nesses tipos). |
| `progressive` | Só `Pass`/`Carry` — mesma fórmula de `gold.match_players.progressive_passes`. |
| `end_x`/`end_y` | Destino do evento — só preenchido pra `Pass` (`pass_end_x`/`_y`) e `Carry` (`carry_end_x`/`_y`); nulo pros demais tipos (StatsBomb não registra destino de pressão/desarme/etc.). |
| `recipient_name` | Só `Pass` — quem recebeu. |
| `counterpress` | Flag StatsBomb bruta, qualquer tipo de evento. |
| `payload.under_pressure` | Só em eventos `Pass` — se o passe foi feito sob pressão. |
| `payload.duel_type` | Só em eventos `Duel` — `Tackle`, `50/50` ou `Aerial Lost` (StatsBomb nunca preenche `duel_outcome` nesse último, ver nota em `match_players` acima). |
| `period` | Mesma semântica de `match_shots.payload.period`, mas coluna top-level aqui (não payload). |

Orientação de eixo: StatsBomb grava `x`/`y` sempre a partir da direção de
ataque do próprio time que fez a ação (`x=120` é sempre o gol que aquele
time ataca, nos dois tempos). Isso já vale igual pros dois lados — não
precisa inverter coordenada por período/mando de campo pra calcular
métricas; inversão só é necessária pra desenhar os dois times num mesmo
campo visual (preocupação de frontend, não de dado).

### `gold.players_agg` (`scope="all"`) — uma linha por jogador, edição inteira

Soma de todas as linhas `match_players` do jogador na edição. Estrutura
igual a `match_players` (mesmos nomes de campo), mais:

| Campo | Significado |
|---|---|
| `games` | `match_id` distintos em que o jogador aparece no lineup. |
| `pass_accuracy` | `accurate_passes / passes * 100`, calculado só aqui (não existe em `match_players`). |
| `benchmark_position` | Coorte de referência do jogador pra percentil (`assign_benchmark_cohorts`, `webapp/player_positions.py`) — calculado só neste escopo. |
| `radar` (JSONB), `radar_dimensions` (JSONB) | Radar por posição contra a referência da edição inteira — ver glossário "Radar/profile_score". |
| `benchmarks` | **Sempre `{}`** — campo reservado, não populado por este pipeline. |

### `gold.teams_agg` — uma linha por seleção, campanha inteira (todas as fases)

Agregado de **todas** as partidas da seleção na edição (grupo + mata-mata),
não só grupo — por isso não serve pra tabela de classificação (ver
`standings` abaixo). `group_name` só é setado quando alguma partida de
grupo da seleção tiver grupo conhecido.

### `gold.standings` — classificação de grupo

Recalculada só com partidas de `stage == "Group Stage"` (agregar todas as
partidas, como `teams_agg` faz de propósito, vazava vitória de mata-mata
pro "jogos" do grupo — bug real já corrigido nesta base). Critério de
ordenação: pontos, depois saldo de gols, depois gols pró — **não aplica
critério de confronto direto** quando FIFA usaria isso pra desempate.

### `gold.edition_summary` — uma linha por edição

Totais (`matches`, `goals`, `xg`, `teams`, `players`, `shots`) mais
`summary.competition_label`/`gender`/`competition_id`/`season_id` (chaves
StatsBomb da temporada, úteis pra depuração/auditoria).

### `gold.api_payloads` — **vazia para StatsBomb**

StatsBomb nunca gera linhas aqui (`GoldServingBuild.api_payloads` sempre
`[]`) — réplicas do sistema de payload pré-computado do 2026 (narrativa,
JSON por partida) não valeram a pena pra uma leitura estrutural de dado
aberto. `DataService` detecta a ausência e cai automaticamente no caminho
"genérico" (calculado em tempo de leitura a partir das tabelas acima),
implementado em `webapp/data_service.py::_generic_match_detail` e vizinhos.

## Glossário — métricas derivadas

- **xG (`statsbomb_xg`)**: modelo próprio da StatsBomb, usado como está —
  este projeto não recalcula.
- **xA**: xG do chute que uma assistência (`pass_shot_assist`) do jogador
  gerou, via `pass_assisted_shot_id` (id do evento `Pass`) → `shot_id`
  (evento `Shot`) → `statsbomb_xg` daquele chute. Soma por jogador/partida.
- **PPDA** ("passes allowed per defensive action", intensidade de pressão):
  passes completos do adversário no terço defensivo próprio (`x <= 72`)
  dividido pelas próprias ações defensivas no terço de pressão (`x >= 48`,
  inclui `Pressure` além de `Interception`/`Duel`/`Block`/`Ball Recovery`).
  Quanto **menor**, mais intensa a pressão.
- **Alto turnover** (`high_turnovers`): recuperação de posse
  (`Interception`/`Duel`/`Block`/`Ball Recovery`) já no terço final de
  ataque (`x >= 80`).
- **Progressivo** (passe ou condução): ganha >=10 unidades StatsBomb rumo
  ao gol **ou** cruza a linha `x=80` pro terço final — mesma fórmula usada
  pelo dashboard de referência (Aula_Cbf) que inspirou esta leitura.
- **Radar / `profile_score`**: por posição (`OUTFIELD_RADAR_CONFIG`/
  `GOALKEEPER_RADAR_CONFIG` em `webapp/player_analytics.py`), cada dimensão
  (Ataque, Criação, Progressão, Passe, Defesa, Duelos, Participação,
  Pressão — ou o conjunto de goleiro) é uma soma ponderada de métricas,
  cada uma convertida em percentil (p05-p95) contra os demais jogadores da
  mesma coorte na edição. `profile_score` combina as dimensões ponderadas
  por importância posicional. Em `players_agg`, a referência é a **edição
  inteira em totais de temporada**; no radar por partida ("Influência",
  calculado ao vivo em `webapp/data_service.py`, não persistido em gold),
  os totais da partida são convertidos pra taxa por-90 antes de comparar
  contra a mesma referência de edição — comparar totais brutos de uma
  partida contra totais de temporada inteira geraria percentil
  artificialmente baixo pra todo mundo.
- **`rating`/`impact_score`**: sempre nulos pra StatsBomb — decisão de
  produto (mantidos exclusivos ao 2026/TheStatsAPI), não lacuna técnica.

## Limitações e ressalvas conhecidas

- **Licença não-comercial** — ver `statsbomb_catalog.md`. Isso restringe
  onde/como esse dado (e qualquer produto derivado dele) pode aparecer.
- **"Leitura editorial", não estatística oficial**: toda métrica derivada
  de texto de resultado (`duel_outcome`, `interception_outcome`,
  `goalkeeper_type` contendo "saved"...) usa correspondência de substring
  best-effort sobre o vocabulário observado nos dados reais — não é uma
  classificação oficial da StatsBomb.
- **Sem posse de bola, faltas, cartões, escanteios agregados por
  partida/edição** — os eventos brutos existem (`foul_committed_card`,
  `bad_behaviour_card`), mas não são agregados neste pipeline hoje.
- **`aerial_won` não é derivável**: confirmado que `duel_outcome` nunca é
  preenchido quando `duel_type == "Aerial Lost"` nos dados reais — não é
  falta de trabalho, é ausência real no dado fonte.
- **`tackles` não é filtrável por período em `gold.match_events`**: o tipo
  específico do duelo (`duel_type`) só está disponível dentro de
  `payload.duel_type`, então dá pra filtrar por período em tempo de
  leitura (feito em `webapp/data_service.py`), mas exige reconstruir a
  contagem ali em vez de usar um agregado pronto.
- **Chaves com dtype instável**: `player_id`/`team_id` chegam como
  `float64` de `events`/`shots` (colunas com linhas sem jogador promovem o
  dtype) mas `int64` de `lineups` — todo join precisa normalizar via
  `str(int(valor))` dos dois lados, senão vira `"15623.0"` vs `"15623"` e o
  join falha silenciosamente (bug real já corrigido nesta base).
- **2023 Feminina sem grupo nativo**: `home_team_group`/`away_team_group`
  vêm nulos da StatsBomb para essa edição — grupos aplicados via tabela
  fixa em `serving.py`, obtidos de rsssf.org, não do dado fonte.
- **Sem dado de campanha por clube/posição inferida estatisticamente**:
  como `resolved_position` já vem do rótulo bruto da StatsBomb (mais
  confiável), este pipeline não roda a mesma heurística estatística usada
  pra TheStatsAPI — os dois métodos coexistem no produto, mas não são o
  mesmo código.
- **`gold.match_shots.penalty_home_score`/`penalty_away_score`**: sempre
  nulos em `gold.matches`; o resultado de uma disputa por pênaltis só é
  reconstruível contando `is_goal` nos chutes com `payload.period == 5`.
