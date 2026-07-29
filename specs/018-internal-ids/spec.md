# Spec: Normalização de IDs internos (eliminar dependência do TheStatsAPI)

## Problema

Toda a base (`gold.matches`, `gold.match_players`, `gold.match_shots`,
`gold.players_agg`, `gold.teams_agg`, `gold.standings`, `gold.api_payloads`,
`ingestion.match_control`) usa os IDs literais do TheStatsAPI (`mt_...`,
`tm_...`, ids de jogador) como chave primária/estrangeira — sem nenhuma FK
declarada, é tudo TEXT casado por convenção. Isso trava dois planos:

1. Uma API pública `/v1/` cujo contrato não pode depender de IDs de terceiro.
2. A ingestão futura de uma segunda fonte (StatsBomb — Copas 2019, 2022,
   2023), que tem seu próprio esquema de IDs para os mesmos jogos/jogadores/
   seleções.

## Objetivo

Migrar para IDs próprios do projeto:

- **ID interno geral**: chave surrogate (`BIGINT GENERATED ALWAYS AS
  IDENTITY`) para cada entidade (match/team/player).
- **`match_key`**: `{ano}-{numero_oficial_fifa}` (ex. `2022-64` = final de
  2022), NÃO a ordem de ingestão nem qualquer numeração derivada
  internamente.
- IDs de fontes externas (TheStatsAPI, futuramente StatsBomb) viram apenas
  referências de mapeamento em `core.external_ids`, nunca chaves primárias.

## Achado que mudou o plano original

As tabelas `gold.*` são **inteiramente reconstruídas a cada build**
(`make thestatsapi-serving` faz TRUNCATE+INSERT atômico a partir do bronze —
ver `specs/006-gold-serving/`). Uma PK surrogate não pode ser gerada dentro
de `gold.*` diretamente — mudaria a cada rebuild, quebrando qualquer URL
pública que a referencie. A identidade interna vive num registro
**persistente, fora do ciclo de rebuild do gold**: o schema novo `core`.

O campo `matchday` do TheStatsAPI **não é** o número oficial FIFA — é a
rodada (matchday 1/2/3 da fase de grupos, repetida em todos os grupos no
mesmo dia). Comprovado: Brasil x Marrocos (grupo C, 13/06) é
`matchday: 1` no TheStatsAPI, mas é a partida oficial **nº 7** — confirmado
contra o FIFA PDF data dictionary já parseado
(`data/parsed/fifa_pdf/year=2026/match=7/match_info.csv`). A fonte correta do
número oficial é `docs/world_cup_2026_official_schedule.csv` (calendário
publicado antes do torneio, 104 linhas, `match_number` 1–104).

## Design

### Schema `core` (novo, `docker/postgres/migrations/002_core_identity_schema.sql`)

- `core.teams(id, display_name, created_at)` e
  `core.players(id, display_name, created_at)` — **sem** `edition_year`:
  entidade "crua", pronta para o mesmo id de fonte reaparecer em outra
  edição/torneio e resolver para o mesmo `internal_id`.
- `core.matches(id, edition_year, match_key UNIQUE, official_match_number,
  created_at)` — carrega `edition_year` porque uma partida pertence
  inerentemente a uma edição.
- `core.external_ids(id, entity_type, internal_id, source, external_id,
  created_at, UNIQUE(source, entity_type, external_id))`.
- `core.official_schedule(edition_year, official_match_number, stage,
  group_name, match_date, venue_name, venue_city, team_a, team_b)` —
  referência estática carregada de `docs/world_cup_2026_official_schedule.csv`
  a cada build (idempotente via upsert); nunca lida em runtime pela API.

`docker/postgres/migrations/003_add_internal_id_columns.sql` adiciona
colunas aditivas (`match_internal_id`, `match_key`,
`home_team_internal_id`, `away_team_internal_id`, `team_internal_id`,
`player_internal_id` conforme a tabela) em `gold.*` — os ids brutos
existentes **não são removidos** (período de transição). Ambas as migrações
têm `_rollback.sql` irmão.

### Derivação do `match_key`

Join `(venue_name normalizado, data local do TheStatsAPI ± 1 dia)` contra
`core.official_schedule` — validado como chave única nas 104 linhas do
calendário oficial, e funciona **sem depender de nomes de seleção** (o
calendário tem placeholders tipo "Group A Runner-up"/"Match 74 Winner" pro
mata-mata antes de definido, e nomes que não batem literalmente com o
TheStatsAPI, ex. "USA" vs "United States"). Só carimba `match_key` quando há
exatamente 1 candidato — ambíguo ou sem candidato fica `NULL` para revisão
manual em vez de chute. `matchday` (rodada) continua existindo como campo à
parte, nunca foi descartado.

Quando o bundle `match_detail` de uma partida no bronze está incompleto (sem
`venue` — caso real: a Final antes do bundle ser totalmente buscado), o join
por venue não tem candidato nenhum. Fallback: casar só pelo nome da fase
(`stage`) contra `core.official_schedule`, sem olhar data — só funciona
quando exatamente 1 linha do calendário tem aquela fase no torneio inteiro
("Final", "Terceiro lugar"; fases com várias partidas, como oitavas de
final, ficam ambíguas e corretamente continuam sem `match_key`).

Um terceiro fallback cobre fases com várias partidas: parsear os
placeholders de vaga do chaveamento no calendário oficial ("Group H
Winner", "Group J Runner-up" — regex `_GROUP_SLOT_RE`), resolvê-los contra
`gold.standings` (posição 1 = 1º colocado, 2 = 2º) e comparar o par de
nomes resolvido contra os times reais da partida. Caso real: Espanha (1º
do grupo H) x Áustria (2º do grupo J) bate com a partida 84 sem precisar de
`venue` nem de nome de fase único. Não cobre "Group X/Y/Z 3º lugar"
(depende de qual dos 12 terceiros colocados se classifica — essa lógica já
existe em `TheStatsApiBronzeService.knockout_state`, fora de escopo aqui)
nem "Vencedor da partida N" (rodadas posteriores, precisam de outra partida
já resolvida). Os três fallbacks compartilham um conjunto `claimed` de
números já atribuídos (de builds anteriores ou reivindicados mais cedo no
mesmo build) para nunca reusar um número — evita colisão com a constraint
`UNIQUE` de `core.matches.match_key`.

**Bug de regressão pego na validação, antes de fechar**: a primeira versão
deste terceiro fallback reconsultava candidatos para **todas** as partidas
a cada build, inclusive as já resolvidas em builds anteriores — como o
próprio número de uma partida já resolvida está em `claimed`, ela ficava
sem candidato pra si mesma, "perdendo" o `match_key` que já tinha (chegou a
zerar 103 das 104 partidas numa rodada intermediária). Corrigido pulando,
logo no início da função, qualquer partida cujo `internal_id` já tenha
`match_key` gravado em `core.matches` de um build anterior — reaproveita o
valor existente sem entrar em nenhuma busca de candidato.

### Pipeline (`src/thestatsapi/identity.py` + `src/thestatsapi/serving.py`)

`identity.resolve_identity_from_build(cur, year, build)` roda **antes** de
qualquer staging em `GoldServingRepository.replace_year` — resolve todo id
distinto no substrato em memória (lookup-or-create em `core.*` +
`core.external_ids`), carimba `*_internal_id`/`match_key` em cada row dict
do **substrato do gold** in-place (colunas Postgres aditivas — ver 003), e
retorna `IdentityMaps` (dicts id-bruto → id-interno). Esses maps alimentam
`identity.enrich_payload()`, um walker recursivo aplicado a **cada payload
JSON** (listagens e detalhe, na geração de `gold.api_payloads`): diferente
das colunas do Postgres, aqui o id bruto é **substituído** pelo id interno
sob o mesmo nome de campo (`match_id`, `team_id`, `player_id`,
`home_team_id`, `away_team_id`, `club_team_id`, `winner_id`,
`eliminated_id`, e um `id` solto dentro de `starting_xi`/`substitutes`/
`comparable_teams`/`comparable_players`, desambiguado por
`_BARE_ID_HINTS`), mais `match_key` ao lado de `match_id`. `club_team_id`
(clube de origem do jogador, ex. "Real Madrid") entra no mesmo `core.teams`
— é só mais uma fonte de nome de "time", coletada de dentro do JSONB
`stats` de `players_agg`/`match_players` (não é coluna de topo do
substrato). Auditoria pós-build (`payload::text ~ '"(mt_|tm_|pl_)...'`)
confirma zero ids brutos em qualquer payload armazenado.

Dois bugs reais, achados só em teste ponta a ponta (nenhum unit test
pegou):
1. **Mutação compartilhada**: `enrich_payload` mutava os dicts *in place*,
   mas vários payloads (`match_detail`, `player_detail` com recorte de
   partida, etc.) compartilham os MESMOS objetos Python vindos de
   `details`/`teams` — enriquecer um payload cedo no gerador corrompia o
   dado bruto que outro payload, mais adiante no mesmo generator, ainda
   precisava ler (o recorte "jogo a jogo" do perfil de jogador ficava
   sempre `available: false` para as 5220 combinações partida×jogador).
   Corrigido com `copy.deepcopy(payload)` antes de `enrich_payload` nos dois
   pontos de `serving.py` que chamam a função.
2. **Comparação de tipo**: depois da troca in-place, `player_id`/`team_id`
   viraram `int` no JSON — uma comparação `===` no frontend entre esse
   valor e o parâmetro da URL (sempre `string`) fazia o modo Comparar
   perder a seleção ao recarregar a página. Corrigido com `String(...)` dos
   dois lados em `findByPublicId`.

### API (`webapp/main.py`, `webapp/gold_payloads.py`)

Rotas de partida/seleção/jogador aceitam `match_key`
(`/api/editions/2026/matches/2026-7`), **o número oficial puro dentro do ano
já dado na rota** (`/api/editions/2026/matches/7` — `resolve_match_ref`
tenta `ref` e `f"{year}-{ref}"`), id interno, ou (fallback) o id bruto do
TheStatsAPI no *path* — nessa ordem de resolução
(`resolve_match_ref`/`resolve_internal_ref`), sempre resolvido no servidor
antes de tocar `gold.api_payloads`. **Nenhum id de fonte externa aparece no
corpo da resposta** — nem em listagem, nem em detalhe. O parâmetro de query
`match_id` de `player_detail` (recorte "jogo a jogo") passa pela mesma
resolução antes de montar a chave `scope` de busca (`match:<id_bruto>`),
já que ele chega de volta de um payload que só tem `match_key`/id interno.

### Frontend (`webapp/static/app.js`)

Como `match_id`/`team_id`/`player_id` agora chegam do backend já como id
interno (mesmo nome de campo, valor trocado), a maior parte do app não
precisou mudar — filtros, comparações e destaque de item selecionado
continuam comparando o mesmo campo de sempre, só que num espaço de id
diferente. `indexIdentity()` (chamado de `getJSON`) constrói o mapa
id-interno→`match_key` a partir de qualquer resposta vista; `publicMatchId()`
usa esse mapa mas **descarta o prefixo `{ano}-` do match_key** antes de
devolver — dentro do app o ano já é o próprio segmento do path
(`/2026/matches/...`), repeti-lo seria redundante. O `match_key` completo
continua sendo o identificador canônico (armazenado como tal em
`core.matches`, útil por si só fora de um path já escopado por edição) —
isso é só uma conveniência de exibição desta SPA, não uma mudança no dado.
`routePath`/`profileHref`/`compareHref` resolvem por esse mapa.
Três pontos que comparavam o id do payload contra o parâmetro da URL
diretamente (seletor de jogador, de seleção, e de comparação) foram
corrigidos para casar por id interno OU bruto, com coerção de tipo
(`findByPublicId`) — sem isso, links/bookmarks antigos (id bruto) ou o
próprio reload de um link novo (id interno como número vs. string da URL)
quebrariam a pré-seleção.

## Fora de escopo (por ora)

- Ingestão dos dados StatsBomb em si — a estrutura de mapeamento já está
  pronta para receber `source='statsbomb'` depois.
- Alteração da separação api-public/api-admin.
- Exportação de dados.
- Rechaveamento da curadoria admin (`curation_repository.py`,
  `jersey_overrides.py`) e das tabelas de controle de ingestão
  (`ingestion.match_control`/`source_fetch_jobs`/`api_usage_log`) — admin
  está desabilitado em produção, e as tabelas de controle são bookkeeping do
  próprio processo de coleta, não fazem parte do modelo de dados exposto.
- Aplicação em produção (VPS) — esta rodada foi só local/teste, conforme
  pedido explícito no prompt original.
- Reconciliação com a branch `api` (tem `webapp/v1/app.py` e já usa o slot de
  migração `002` para outra coisa — `002_public_api.sql`). Não resolvido
  ainda; ver `wc-internal-ids-migration-progress` (memória).
