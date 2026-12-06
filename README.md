# World Cup Analytics

World Cup Analytics is a local analytics project for exploring FIFA World Cup data with a bronze/silver/gold data pipeline and a FastAPI-served web application.

The application supports multiple editions from two sources:

- 2026: TheStatsAPI (match-level data, Postgres `gold`/`core` schema, the deepest product experience).
- 2019, 2022, 2023: StatsBomb open data (event-level, also served from Postgres `gold`/`core` — see `src/statsbomb/` and `specs/019-statsbomb-multi-edition/`). 2019 and 2023 are the Women's World Cup.
- 1958-2018 (a handful of editions StatsBomb has published): granular event data served from the older all-Parquet pipeline, no dedicated visual identity.

Postgres is the source of truth for any edition materialized into `gold.*`; Parquet under `data/` remains the staging/rollback layer for historic StatsBomb editions and the fallback for editions without a Postgres substrate.

## Primary Web Application

The product interface is a FastAPI-served web application with an edition
switcher at the top, navigation derived from data coverage, and a cross-edition
history area.

The edition pages prioritize sports analysis: KPIs, rankings, scorecards,
goals-versus-xG comparison, shot maps, match-level xG flow, and mirrored FIFA
official metrics. Source availability is kept in a separate technical view.

Build and start the web application:

```bash
make web_build
make web_up
```

Open:

```text
http://localhost:8010
```

Stop it with:

```bash
make web_down
```

The web API is read-only and consumes the same Parquet and CSV outputs used by
the existing dashboard.

## What Exists Today

### Data Pipeline

The project uses layered parquet datasets:

- `data/bronze/statsbomb/world_cup/`: raw extracted StatsBomb competition data.
- `data/silver/world_cup/`: normalized events, matches, shots, metadata, and player dimensions.
- `data/gold/world_cup/`: application-ready analytical tables.

Current gold outputs include:

- Match summary.
- Team shot summary.
- Match/team shot summary.
- xG timeline.
- Player shots.
- Player offensive summary.
- Tournament group structure for 2026.
- Tournament fixture placeholders for 2026.

FIFA PDF outputs are written as CSV datasets:

- Bronze audit: documents, page text, and raw extracted table cells.
- Silver domains: match summary, team key statistics, phases of play,
  attempts at goal, player metrics, and extraction issues.

### 2026 Competition Structure

The app has a local gold seed for the 2026 World Cup:

- `gold_tournament_groups`: 12 groups with four teams each.
- `gold_tournament_fixtures`: group-stage scheduled placeholders and knockout placeholders from Round of 32 through the final.

These tables allow the UI to show the 2026 tournament structure before match results exist.

## How To Run

Build/start the Docker services:

```bash
make build
make up
```

Run the StatsBomb pipeline (bronze extract -> silver -> Postgres gold, per edition):

```bash
make statsbomb-pipeline YEAR=2019
make statsbomb-pipeline YEAR=2022
make statsbomb-pipeline YEAR=2023
make tournament_structure
```

Omit `YEAR=` to run every configured StatsBomb season (10 editions, 1958-2023).

Start the web application:

```bash
make web_up
```

The app is served at:

```text
http://localhost:8010
```

Use the edition selector in the application header to switch editions (2026
default). Views that require granular event coordinates remain available only
when the selected edition provides them.

## Useful Commands

Extract a single StatsBomb season to bronze parquet:

```bash
make statsbomb-extract YEAR=2023
```

Build silver parquet from bronze (per edition):

```bash
make statsbomb-silver YEAR=2023
```

Build the Postgres gold/core substrate from silver (per edition):

```bash
make statsbomb-serving YEAR=2023
```

Generate the 2026 tournament structure:

```bash
make tournament_structure
```

Validate StatsBomb bronze/silver coverage and Postgres gold/core consistency:

```bash
make statsbomb-validate
```

### Ingest TheStatsAPI 2026 data

TheStatsAPI is the structured source prepared for World Cup 2026 schedule and
match-level data. Add the API key to `.env`:

```text
THESTATSAPI_API_KEY=...
```

The default World Cup registry uses:

- `competition_id`: `comp_6107`
- `season_id`: `sn_118868`
- base URL: `https://api.thestatsapi.com/api`

The observed Bronze contract is documented in
[`docs/thestatsapi_data_dictionary.md`](docs/thestatsapi_data_dictionary.md)
and
[`docs/thestatsapi_data_dictionary.csv`](docs/thestatsapi_data_dictionary.csv).

Fetch the 2026 core data. This includes fixtures/schedule, official standings,
and the `ingestion.match_control` upsert:

```bash
make thestatsapi-fixtures
```

Fetch the raw bundle for one match:

```bash
make thestatsapi-match MATCH_ID=<match_id>
```

Run the environment smoke test for the opening match, Mexico x South Africa:

```bash
make thestatsapi-opening-match
```

This command refreshes/uses the schedule, finds the fixture by team names, and
fetches the full match bundle for the discovered `match_id`. Use the force
variant when you intentionally want to re-hit the API:

```bash
make thestatsapi-opening-match-force
```

Fetch partial coverage for every World Cup 2026 group-stage match:

```bash
make thestatsapi-group-stage
```

This resumable profile fetches `match_detail` and `match_referee` for all 72
group-stage fixtures and `match_stats` for fixtures whose schedule status is
finished. It provides match context and the main team comparison while avoiding
the larger player/event payloads. To add lineups, player stats, events and
shotmap for every finished fixture, run:

```bash
make thestatsapi-group-stage-rich
```

Both commands reuse successful jobs and existing Bronze files. They can be
partitioned for a pilot or a future Airflow task without changing the storage
contract:

```bash
make thestatsapi-group-stage GROUP=A
make thestatsapi-group-stage-rich GROUP=B LIMIT=2
make thestatsapi-group-stage REFRESH_FIXTURES=1 REQUEST_INTERVAL=6
```

`REQUEST_INTERVAL` controls the delay between requests and defaults to 5.2
seconds, matching the currently observed account limit of 12 requests per
minute. `REFRESH_FIXTURES=1` intentionally refreshes the schedule before the
selection; match endpoint responses remain idempotent unless `--force` is used
directly in the Python command.

The bundle currently requests:

- `match_detail` (optional; provides venue and city through
  `/football/matches/{match_id}`)
- `lineups`
- `match_stats`
- `player_stats`
- `events` (stored under this internal name; TheStatsAPI currently serves it
  through the match `timeline` route)
- `shotmap`
- `match_referee` (optional; official route
  `/football/matches/{match_id}/referee`)

The optional detail and referee endpoints do not block the bundle. A 404 or
empty match detail simply leaves venue data absent. A 404, empty response, or
`referee: null` is stored as `unavailable`; the remaining endpoints continue.
The current official schema documents only the main `referee` object. The web
adapter also accepts nullable fields for assistants, fourth official, VAR and
AVAR if the provider adds them to a response later.

Each response is stored independently in Bronze JSON under:

```text
data/bronze/thestatsapi/world_cup/2026/
  standings/
    response.json
    metadata.json
  matches/match_id=<match_id>/match_detail/
    response.json
    metadata.json
  matches/match_id=<match_id>/match_referee/
    response.json
    metadata.json
```

Every raw response gets a `metadata.json` with source, endpoint name, fetch
stage, request URL, fetch timestamp, HTTP status and response hash. The
ingestion layer is idempotent: successful jobs with existing Bronze files are
not requested again unless the force targets are used:

```bash
make thestatsapi-fixtures-force
make thestatsapi-match-force MATCH_ID=<match_id>
```

The database control tables are:

- `ingestion.match_control`
- `ingestion.source_fetch_jobs`
- `ingestion.api_usage_log`

The manual scripts are intentionally shaped like future Airflow tasks: one
command refreshes fixtures and standings, and one command fetches a match bundle by
`match_id`. Endpoint failures are isolated, so a 404/empty endpoint is marked
`unavailable`, while the remaining endpoints continue. Rate limits and 5xx
responses use bounded retry/backoff in the client.

The serving Gold build is reconstructed from local Bronze only. It does not
call TheStatsAPI. The build materializes the PostgreSQL substrate in schema
`gold` (`matches`, `match_players`, `match_shots`, `players_agg`, `teams_agg`,
`standings`, `edition_summary`) and the ready-to-serve JSON contracts in
`gold.api_payloads` using staging tables and an atomic transaction:

```bash
make thestatsapi-silver
make thestatsapi-serving
make thestatsapi-gold
```

For squad-number curation, the Wikipedia squad page is used as the primary
review source for `webapp/jersey_overrides.py` without becoming a runtime
dependency. The helper below downloads the public squad table, matches player
names against local Bronze lineups and writes review artifacts:

```bash
make thestatsapi-wikipedia-jerseys
```

The output is written to
`data/admin/jersey_curation/wikipedia_2026_candidates.json`, with an optional
Python snippet in `data/admin/jersey_curation/wikipedia_2026_snippet.py`.
Players that could not be matched automatically are listed for manual review in
`data/admin/jersey_curation/wikipedia_2026_unmatched.csv`, including their
Wikipedia shirt number and position. Fill `player_id_curado` when you know the
local TheStatsAPI id. The next helper run preserves that manual cell and
includes rows with `player_id_curado` in the generated snippet, using the
Wikipedia shirt number from the same row.
The public UI trusts `webapp/jersey_overrides.py`, not Wikipedia at request
time; use the artifacts to audit or refresh that explicit dictionary.

`make thestatsapi-gold` is kept as a compatibility alias for the same serving
builder. Use `python -m thestatsapi.serving --dry-run` inside the app container
when you only want to validate Bronze readability and row counts without
writing PostgreSQL.

For the public 2026 API path, `gold.api_payloads` is the serving source. The
Bronze files remain the rebuild source, but are not read during public requests
once the app is running against the standard `data` or `/app/data` root. If a
payload is missing, the endpoint returns a product-safe unavailable response
instead of rebuilding from Bronze inside the request. Isolated test/dev roots
can still use the legacy Bronze path when Gold is not enabled.

Phase 3 cutover latency was measured inside the Docker app container against
the local PostgreSQL service after `make thestatsapi-serving`. The route path
serves raw JSON from `gold.api_payloads` without rehydrating the payload in
Python:

| Endpoint | p50 | p95 | Payload |
| --- | ---: | ---: | ---: |
| `/overview` | 32 ms | 48 ms | 2.2 MB |
| `/competition` | 13 ms | 16 ms | 86 KB |
| `/matches` | 13 ms | 14 ms | 97 KB |
| `/teams` | 16 ms | 19 ms | 330 KB |
| `/shots` | 36 ms | 47 ms | 3.3 MB |
| `/matches/{match_id}` | 25 ms | 33 ms | 1.7 MB |
| `/teams/{team_id}` | 21 ms | 24 ms | 1.4 MB |
| `/players/{player_id}` | 12 ms | 14 ms | 121 KB |
| `/players/{player_id}?scope=match` | 12 ms | 15 ms | 65 KB |
| `/availability` | 11 ms | 13 ms | 1 KB |
| `/profiles` | 170 ms | 201 ms | 14 MB |
| `/players` | 1200 ms | 2956 ms | 87 MB |

All measured routes except `/players` and `/profiles` are under the 100 ms
target. Those two endpoints now avoid Bronze reads, but still exceed the target
because the current frontend contract ships very large full-edition payloads.
The next optimization should split or compact those contracts before treating
the 100 ms target as complete for the full surface.

Generate the internal player-position inference diagnostic without changing Bronze data:

```bash
make thestatsapi-position-report
```

The report is written to `artifacts/diagnostics/player_position_inference_2026.json`.
It separates per-match roles from the minutes-weighted tournament summary and flags
low-confidence, multifunctional, or unmapped cases for future review.

### Internal curation area

Player and team overrides are stored separately from ingestion data in
`data/admin/world_cup_admin.db`. Enable the internal area locally with:

```env
ENABLE_ADMIN_TOOLS=true
ADMIN_API_KEY=replace_with_a_long_random_key
ADMIN_DATABASE_PATH=data/admin/world_cup_admin.db
```

Start the web application and open `http://127.0.0.1:8010/admin/teams`.
The admin route is not included in public navigation. In shared environments,
keep an `ADMIN_API_KEY` configured and restrict the route at the network layer.
Overrides follow `manual > inferred > API` and never modify Bronze responses.

### Process FIFA 2026 PDFs

Add new reports to:

```text
data/pdf/inbox/
```

Then process every PDF in the inbox:

```bash
make fifa_pdf
```

To process the reference report directly:

```bash
make fifa_pdf_file
```

To save an isolated, auditable execution with its parsed products:

```bash
make fifa_pdf_snapshot
```

Snapshots are written to `data/runs/fifa_pdf/2026/<run_id>/` with bronze and
silver CSVs, `manifest.json`, and `execution.txt`.

### Publish match-oriented products

The canonical analytical output is partitioned by year and official match
number:

```bash
make fifa_match_products
```

To publish the reference PDF directly:

```bash
make fifa_match_products_file
```

Example output:

```text
data/parsed/fifa_pdf/year=2026/match=7/
```

This directory contains only sports-oriented CSV products and its own
`data_dictionary.csv`. The hidden `_manifest.json` is used only for
idempotency and version control. See `docs/fifa_match_products_dictionary.md`.

The pipeline is incremental. A SHA-256 based `document_id` prevents duplicate
rows when the same file is processed again, even if it has been renamed.

Generated datasets:

```text
data/bronze/fifa_pdf/world_cup/2026/
  documents.csv
  pages.csv
  raw_tables.csv

data/silver/fifa_pdf/world_cup/2026/
  match_summary.csv
  team_key_statistics.csv
  phases_of_play.csv
  attempts_at_goal.csv
  player_metrics.csv
  extraction_issues.csv
```

The physical-data pages in some FIFA reports use custom embedded fonts. The
pipeline preserves the original value and lowers extraction confidence whenever
a numeric value cannot be normalized safely.

## Current Design Direction

The product interface is the FastAPI web application under `webapp/`, with an
editorial sports identity (dark cards, strong typography, colored accents). The
frontend is a single-page application in vanilla JavaScript served from
`webapp/static/`.

## Known Gaps

- Assists are not available yet because the current silver events table does not preserve detailed pass/assist fields from the original event payload.
- Historical group letters are inferred from group-stage match components when the local gold layer does not contain explicit group labels.
- 2026 fixtures are placeholders. Real dates, venues, scores, and standings should be updated incrementally when data becomes available.
- Country flags and team/player display-name administration are not implemented yet.

## What Will Be Implemented Next

Planned next steps:

- Add a local country/team dimension with display names, common names, country codes, and flag asset paths.
- Add player identity support with full name and common display name.
- Preserve pass/assist fields in the silver event layer and publish a gold assists leaderboard.
- Improve 2026 tournament updates so fixtures, standings, and knockout progression can be refreshed incrementally.
- Add admin-friendly maintenance flows for flags and player/team names.
- Refine the team page with defensive metrics when the required gold tables are available.
- Keep expanding tests around tournament structure, group standings, and display-name fallbacks.
