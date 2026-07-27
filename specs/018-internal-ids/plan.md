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
   Validado: 49 teams / 1248 players / 104 matches resolvidos, 102/104
   `match_key` (as 2 exceções são partidas sem bundle `match_detail`
   completo no bronze — sem `venue`, não há como casar; não é bug de join).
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
