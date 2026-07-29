-- Colunas novas e aditivas em gold.* apontando para core.* — nenhuma coluna
-- antiga é removida ou deixa de ser populada nesta migração. Os valores são
-- preenchidos por `scripts/backfill_core_identity.py` (backfill único) e,
-- daqui pra frente, pelo próprio builder do serving
-- (`src/thestatsapi/identity.py`, chamado de dentro de
-- `src/thestatsapi/serving.py`) a cada rebuild.
--
-- match_key só existe em gold.matches (é o identificador público da
-- partida); as demais tabelas usam match_internal_id/team_internal_id/
-- player_internal_id para join.

ALTER TABLE gold.matches
    ADD COLUMN IF NOT EXISTS match_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS match_key TEXT,
    ADD COLUMN IF NOT EXISTS home_team_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS away_team_internal_id BIGINT;

ALTER TABLE gold.match_players
    ADD COLUMN IF NOT EXISTS match_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS team_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS player_internal_id BIGINT;

ALTER TABLE gold.match_shots
    ADD COLUMN IF NOT EXISTS match_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS team_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS player_internal_id BIGINT;

ALTER TABLE gold.players_agg
    ADD COLUMN IF NOT EXISTS player_internal_id BIGINT,
    ADD COLUMN IF NOT EXISTS team_internal_id BIGINT;

ALTER TABLE gold.teams_agg
    ADD COLUMN IF NOT EXISTS team_internal_id BIGINT;

ALTER TABLE gold.standings
    ADD COLUMN IF NOT EXISTS team_internal_id BIGINT;

CREATE INDEX IF NOT EXISTS idx_gold_matches_match_key ON gold.matches (match_key);
CREATE INDEX IF NOT EXISTS idx_gold_matches_internal_id ON gold.matches (match_internal_id);
CREATE INDEX IF NOT EXISTS idx_gold_match_players_internal_ids ON gold.match_players (match_internal_id, player_internal_id);
CREATE INDEX IF NOT EXISTS idx_gold_players_agg_internal_id ON gold.players_agg (player_internal_id);
CREATE INDEX IF NOT EXISTS idx_gold_teams_agg_internal_id ON gold.teams_agg (team_internal_id);
