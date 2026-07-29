# Plano técnico e status: Normalização de IDs internos

## Fluxo

```text
bronze JSON (TheStatsAPI, ids brutos)
 -> build_gold_substrate() (em memória, ids ainda brutos)
 -> identity.resolve_identity_from_build() (lookup-or-create em core.*,
    carimba *_internal_id/match_key nas colunas gold.* in-place)
 -> geração de api_payloads: deepcopy do payload + enrich_payload()
    (troca id bruto -> id interno NO MESMO campo, nunca nas colunas gold.*)
 -> staging + swap em gold.* (como antes, agora com as colunas novas)
 -> FastAPI: aceita match_key/id interno/id bruto no path (e no query
    param match_id de player_detail), resolve para o id bruto no
    servidor (gold_payloads.resolve_*_ref) e serve — corpo da resposta
    nunca carrega o id bruto
```

## Ordem de execução (fases do prompt original, com checkpoint a cada uma)

1. **Levantamento do estado atual** — feito via agente de exploração +
   inspeção direta do schema/DDL. Ver achados na seção correspondente do
   `spec.md`.
2. **Schema novo** (`core`) + colunas aditivas em `gold.*` — migrações 002/003
   (com rollback), aplicadas e validadas localmente (contagens antes/depois
   idênticas: 104 matches, 5220 match_players, 2530 match_shots, 3289
   players_agg, 48 teams_agg/standings).
3. **`external_ids` populada + `match_key`** — resolvido pelo pipeline
   (`identity.py`), não por um script de backfill separado: como `gold.*` é
   sempre reconstruído do zero a partir do bronze, rodar
   `make thestatsapi-serving` uma vez já popula `core.*` por completo.
   Validado: teams/players/104 matches resolvidos, 103/104 `match_key` — a
   1 exceção restante (`mt_019700818`, oitavas Espanha x Áustria) é uma
   partida sem bundle `match_detail` completo no bronze (sem `venue`) *e*
   cuja fase (`round_of_32`) tem várias partidas — nem o join por venue+data
   nem o fallback por fase (item 9) conseguem desambiguar sem chutar; não é
   bug de join, fica para quando o bundle for re-extraído.
4. **Código do pipeline** — `identity.py` integrado em
   `GoldServingRepository.replace_year`, rodando antes do staging.
5. **API** — rotas de partida/seleção/jogador aceitam `match_key`/id
   interno/id bruto no path; resolvido sempre no servidor.
6. **Frontend** — `app.js` monta URLs com os ids novos; testado em browser
   real (Playwright headless) ponta a ponta: listagem → detalhe de partida
   (clique e deep-link direto), jogador → perfil, seleção → perfil, comparar
   (dois jogadores, deep-link de reload). Zero erros de console/página.
7. **Validação** — queries de contagem, FKs órfãs, `match_key` duplicado,
   partidas sem `match_key`: todas rodadas, resultado documentado no
   `spec.md` e na memória `wc-internal-ids-migration-progress`. Suite de
   testes (`unittest` + `pytest`, 150 casos relevantes) passando sem
   regressão em cada checkpoint.
8. **Remoção dos ids brutos das respostas públicas** — inicialmente
   entregue como campos aditivos (ids antigos e novos convivendo); depois
   convertido para substituição in-place no mesmo campo (ver `spec.md`),
   fechando o requisito por completo. Exigiu uma auditoria dedicada
   (`payload::text ~ '"(mt_|tm_|pl_)...'`) que revelou variantes de nome de
   campo não cobertas na primeira passada (`club_team_id`, `winner_id`/
   `eliminated_id`, `id` solto em lineups/comparáveis) e dois bugs reais só
   visíveis em teste de browser (mutação compartilhada entre payloads do
   mesmo build; comparação de tipo string/number no frontend) — ambos
   corrigidos e revalidados (testes + browser) antes de fechar.
9. **Ajuste de ergonomia da URL + fallback de `match_key` por fase** — pedido
   do usuário depois de usar o app rodando local: (a) URL de partida dentro
   do app usa só o número oficial (`/2026/matches/104`), já que o ano é o
   próprio segmento do path — `match_key` completo continua sendo o
   identificador canônico, a API só passou a aceitar o número puro como
   atalho (`resolve_match_ref` tenta `ref` e `f"{year}-{ref}"`); (b) a Final
   (Argentina x Espanha) não tinha `match_key` por falta de `venue` no
   bronze, então caía pro id interno bruto no link (`/2026/matches/50`) — 
   `_stamp_match_keys` ganhou um fallback por nome de fase (só funciona
   quando a fase ocorre uma única vez no torneio, ex. "Final"/"Terceiro
   lugar" — não ajuda fases com várias partidas, como oitavas). Revalidado
   com testes + browser (clique no card de partida agora produz
   `/2026/matches/<n>`, deep-link de `/2026/matches/104` carrega Argentina x
   Espanha).
10. **Terceiro fallback de `match_key` (bracket-slot) — última partida sem
    `match_key` fechada**. A oitavas Espanha x Áustria tinha o mesmo problema
    de `venue` ausente, mas numa fase com várias partidas (o fallback por
    fase do item 9 não desambigua sozinho). Resolvido sem nenhum dado novo:
    os placeholders de vaga do calendário oficial ("Group H Winner"/"Group J
    Runner-up") batem contra `gold.standings` já calculado (Espanha 1º do
    grupo H, Áustria 2º do grupo J → partida 84). **Bug de regressão real
    pego antes de fechar**: a implementação inicial reprocessava até as
    partidas já resolvidas em builds anteriores, e como o próprio número de
    cada uma já estava no conjunto de "números reivindicados", cada partida
    "competia" consigo mesma e perdia o `match_key` — uma rodada
    intermediária chegou a zerar 103 das 104 partidas (visível no app: o
    card "Disputa de 3º lugar" linkava para `/2026/matches/65`, o id interno,
    em vez de `/2026/matches/103`). Corrigido pulando partidas já resolvidas
    antes de qualquer busca de candidato — validado com uma segunda rodada
    completa: `without_match_key=0`, zero `match_key` duplicado, 150 testes
    passando, e navegação em browser confirmando `/2026/matches/1`, `/104`
    e `/84` corretos, e o clique no card "Disputa de 3º lugar" produzindo
    `/2026/matches/103`.

## Pendências conhecidas (não bloqueiam o que foi pedido, mas ficam registradas)

- **Reconciliação com a branch `api`** — tem `webapp/v1/app.py` (a API
  pública real que motivou esse trabalho) e já usa o slot de migração `002`
  para `002_public_api.sql`, além de editar os mesmos dois arquivos
  (`webapp/gold_payloads.py`, `webapp/main.py`). Migrações `002`/`003` deste
  spec precisarão ser renumeradas se/quando as branches forem unificadas.
- **Curadoria admin e tabelas de controle de ingestão** — deliberadamente
  fora de escopo (ver `spec.md`), mas a estrutura (`core.external_ids`) já
  comporta migrá-las depois com uma consulta a mais.
- **VPS** — nada foi tocado em produção; esta rodada inteira rodou contra o
  Postgres local do `docker compose`.
