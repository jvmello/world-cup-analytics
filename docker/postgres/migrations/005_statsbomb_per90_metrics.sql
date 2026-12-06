-- Adds the per-90 metrics needed for the StatsBomb analytics-parity effort
-- (see wc-player-identity-links / the rating-impact_score-cut plan) —
-- passing/duels/dribbles/defensive-actions/pressing/goalkeeping counts that
-- StatsBomb's own event stream already supports but never reached gold.
-- `src/gold_schema.py`'s SCHEMA_STATEMENTS only runs `CREATE TABLE IF NOT
-- EXISTS`, so it never alters gold.match_players/gold.players_agg once they
-- already exist — these ADD COLUMN IF NOT EXISTS statements are what
-- actually apply the new columns here, same reasoning as 003.

ALTER TABLE gold.match_players
    ADD COLUMN IF NOT EXISTS passes NUMERIC,
    ADD COLUMN IF NOT EXISTS accurate_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS key_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS duels_won NUMERIC,
    ADD COLUMN IF NOT EXISTS successful_dribbles NUMERIC,
    ADD COLUMN IF NOT EXISTS tackles NUMERIC,
    ADD COLUMN IF NOT EXISTS interceptions NUMERIC,
    ADD COLUMN IF NOT EXISTS clearances NUMERIC,
    ADD COLUMN IF NOT EXISTS recoveries NUMERIC,
    ADD COLUMN IF NOT EXISTS saves NUMERIC,
    ADD COLUMN IF NOT EXISTS pressures NUMERIC,
    ADD COLUMN IF NOT EXISTS counterpressures NUMERIC;

ALTER TABLE gold.players_agg
    ADD COLUMN IF NOT EXISTS passes NUMERIC,
    ADD COLUMN IF NOT EXISTS accurate_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS pass_accuracy NUMERIC,
    ADD COLUMN IF NOT EXISTS key_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS duels_won NUMERIC,
    ADD COLUMN IF NOT EXISTS successful_dribbles NUMERIC,
    ADD COLUMN IF NOT EXISTS tackles NUMERIC,
    ADD COLUMN IF NOT EXISTS interceptions NUMERIC,
    ADD COLUMN IF NOT EXISTS clearances NUMERIC,
    ADD COLUMN IF NOT EXISTS recoveries NUMERIC,
    ADD COLUMN IF NOT EXISTS saves NUMERIC,
    ADD COLUMN IF NOT EXISTS pressures NUMERIC,
    ADD COLUMN IF NOT EXISTS counterpressures NUMERIC;
