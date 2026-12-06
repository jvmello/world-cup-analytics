# Runbook de deploy: 2018, 2019, 2022 e 2023 (StatsBomb) + correções das Fases 1–4

Quem executa: você, na VPS (o Claude não tem acesso e nunca commita). Estimativa: 30–45 min, sendo ~12 min o
rebuild do 2026. Faça em horário de pouco tráfego.

**Escopo que sobe:** só edições homologadas e completas (`webapp/editions.py`): 2018, 2019, 2022, 2023 e 2026.
1958–1990 são amostras parciais e **não** entram — por isso **sempre passe `--year`** ao rodar o `statsbomb.serving`
(sem ele o script percorre as 10 temporadas).

## 0. Antes (na sua máquina)

1. Revise o working tree desta branch, faça os commits e o merge em `master` (o CHANGELOG está em "Não lançado";
   vire a seção em `vX.Y.Z — data` se for marcar release).
2. `git push` de `master`.

## 1. Na VPS: segurança primeiro

```bash
cd ~/projects/jvmello-infra
set -a; . ./.env; set +a

# 1a. dump manual antes de mexer (o pg_dump diário continua existindo, mas este é o ponto de retorno)
docker compose exec -T worldcup-db pg_dump -U "$WORLDCUP_DB_USER" -d "$WORLDCUP_DB_NAME" -Fc \
  > backups/worldcup/pre-statsbomb-$(date +%F).dump

# 1b. pausar o cron de sync (evita um thestatsapi.sync concorrente com o rebuild)
crontab -l > /tmp/crontab.bak && crontab -l | sed 's#^\(.*thestatsapi.sync.*\)$#\#PAUSADO \1#' | crontab -
```

## 2. Código e imagem do web

```bash
(cd ../world-cup-analytics && git pull)
docker compose up -d --build worldcup-web      # requirements.web.txt ganhou matplotlib/mplsoccer/seaborn
```
Sem o rebuild, `/api/editions/<ano>/matches/<id>/pressure-map.png` quebra (ImportError). O Caddy já tem
`encode gzip`; o app agora também comprime (não há conflito, o Caddy pula o que já vem comprimido).

## 3. Migrações (ANTES de qualquer rebuild do gold), em ordem

Todas são aditivas (`ADD COLUMN IF NOT EXISTS` / `CREATE TABLE IF NOT EXISTS`) e têm `_rollback.sql`.

```bash
for n in 004_player_identity_links 005_statsbomb_per90_metrics 006_match_pressing_metrics \
         007_progressive_and_pressured_pass_metrics 008_match_events_period \
         009_match_players_starter 010_match_players_finished; do
  echo "== $n"
  docker compose exec -T worldcup-db psql -v ON_ERROR_STOP=1 -U "$WORLDCUP_DB_USER" -d "$WORLDCUP_DB_NAME" \
    < ../world-cup-analytics/docker/postgres/migrations/$n.sql
done
```
(Se a 002/003 da `internal-ids` já foi aplicada em 2026-07-29, não repita.)

## 4. Dados StatsBomb (silver, ~44 MB) — da sua máquina para a VPS

O `statsbomb.serving` lê só o **silver** (`matches`, `lineups`, `events`, `shots`). Bronze é opcional (rollback).

```bash
cd ~/projects/world-cup-analytics
for y in 2018 2019 2022 2023; do
  for t in matches lineups events shots; do
    rsync -R "data/silver/world_cup/./$t/edition_year=$y.parquet" \
      <usuario>@<vps>:projects/world-cup-analytics/data/silver/world_cup/
  done
done
```
Alternativa sem rsync: `docker compose run --rm worldcup-pipeline python -m statsbomb.extract --year N` e
`python -m statsbomb.silver --year N` (o container sai pela rede `edge`; baixa ~96 MB do GitHub público).

## 5. Rebuild do gold (um por vez; o web pode ficar no ar)

```bash
cd ~/projects/jvmello-infra
for y in 2022 2018 2019 2023; do
  docker compose run --rm worldcup-pipeline python -m statsbomb.serving --year $y
done
# 2026: OBRIGATÓRIO desde 2026-12-05 (antes era "recomendado"). Além de o payload /players cair de 73 MB para ~16 MB e
# o NaN deixar de virar texto, o jogo de 3º lugar (2026-103) só deixa de aparecer como "Fase de grupos" depois deste
# rebuild (o provedor não manda stage_name nele; a correção está em webapp/thestatsapi_service.py::_fallback_stage). ~12 min.
# Rode dentro de tmux/screen: não interrompa no meio.
docker compose run --rm worldcup-pipeline python -m thestatsapi.serving
```
O `statsbomb.serving --year N` acima também é obrigatório para os **gols contra** (agora gravados em `gold.match_events` como
`Own Goal Against`; sem o rebuild o hero das edições StatsBomb continua listando só os gols de chute, como antes).
Cada linha de saída deve trazer `without_match_key=0`. Espere crescimento de ~300 MB no Postgres (`match_events`
das 4 edições ≈ 580 mil linhas) e nos dumps diários.

## 6. Conferir (SQL + HTTP)

```bash
Q() { docker compose exec -T worldcup-db psql -U "$WORLDCUP_DB_USER" -d "$WORLDCUP_DB_NAME" -At -F ' | ' -c "$1"; }
# partidas por edição: 2018=64, 2019=52, 2022=64, 2023=64, 2026=104 — e nenhuma sem match_key
Q "select edition_year, count(*), count(*) filter (where match_key is null) from gold.matches where edition_year in (2018,2019,2022,2023,2026) group by 1 order by 1;"
# gols contra gravados no gold (2018 deve ter ao menos 12 jogos afetados; 0 = rebuild não rodou)
Q "select edition_year, count(*) from gold.match_events where event_type='Own Goal Against' and edition_year in (2018,2019,2022,2023) group by 1 order by 1;"
# disputas de pênaltis: 2018=4, 2019=1, 2022=5, 2023=3
Q "select edition_year, count(*) from gold.matches where decided_by='penalties' and edition_year in (2018,2019,2022,2023) group by 1 order by 1;"
# nenhum 'NaN' em texto e nenhum minuto absurdo
Q "select (select count(*) from gold.players_agg where position='NaN'), (select max(minutes_played) from gold.match_players where edition_year<>2026);"
# nenhum id bruto do provedor vazando na API do 2026 (deve ser 0)
Q "select count(*) from gold.api_payloads where edition_year=2026 and payload::text ~ '\"(mt_|tm_|pl_)[0-9A-Za-z]+\"';"

curl -s https://worldcup.jvmello.dev/api/editions | python3 -m json.tool | grep '"year"'     # 2026,2023,2022,2019,2018
curl -s -o /dev/null -w '%{http_code}\n' https://worldcup.jvmello.dev/1990                  # 404 (página "Edição não disponível")
curl -s -o /dev/null -w '%{http_code} %{size_download}\n' -H 'Accept-Encoding: gzip' https://worldcup.jvmello.dev/api/editions/2022/matches/2022-64
```
Perfil de jogador (colisão de IDs, corrigida em 2026-12-05): `/2022/profile?type=player&id=2664` deve abrir **Mbappé** no corpo da página
(não Bremer); `/2026/matches/2026-103` deve dizer "Disputa de 3º lugar".
No navegador (hard reload): a final de 2022 mostra "Argentina venceu nos pênaltis por 4–2" e 6 gols; 2019 → Competição →
"Melhores terceiros" (4 de 6); `/2018` com o visual azul/vermelho/dourado; Jogadores → campinho de posições.

## 7. Reativar o sync

```bash
crontab /tmp/crontab.bak
```

## Rollback

* **Só o app:** `(cd ../world-cup-analytics && git checkout <commit-anterior>) && docker compose up -d --build worldcup-web`.
  O app antigo ignora as colunas novas (`SELECT *`).
* **Dados:** `pg_restore -c -d "$WORLDCUP_DB_NAME" backups/worldcup/pre-statsbomb-<data>.dump` (ou rode os
  `*_rollback.sql` de 010 até 004, nessa ordem inversa).

## Pontos de atenção (já conhecidos)

* **Logo StatsBomb (licença, cláusula 1.4):** o logo oficial já está versionado em `webapp/static/statsbomb-logo.png` (rodapé das edições StatsBomb e `/about`); o `git pull` do passo 2 já o traz. Confirme após o deploy: `curl -s -o /dev/null -w '%{http_code}\n' https://worldcup.jvmello.dev/static/statsbomb-logo.png` → 200. Nunca substitua por versão redesenhada.
* **2018:** a numeração dos 16 jogos simultâneos das rodadas finais segue a ordem da StatsBomb (decisão tomada).
* O primeiro PNG de pressão após subir o container leva ~3–4 s (import do matplotlib); depois fica em cache de memória.
* `GOLD_SUBSTRATE_TTL_SECONDS` (padrão 60) controla o cache das tabelas pequenas; após um rebuild, até 1 min de defasagem.
