-- Adds progressive-pass/carry, pressured-pass, and long-ball metrics to
-- gold.match_players/gold.players_agg — computed once at StatsBomb build
-- time in src/statsbomb/serving.py from pass/carry destination coordinates
-- (silver.py phase B) that were previously extracted but never aggregated.
-- These populate the (until now always-empty, for every source)
-- "Progressão"/"Passe longo" radar dimensions in webapp/player_analytics.py.
-- src/gold_schema.py's SCHEMA_STATEMENTS only runs `CREATE TABLE IF NOT
-- EXISTS`, so it never alters these tables once they already exist — these
-- ADD COLUMN IF NOT EXISTS statements are what actually apply the new
-- columns here, same reasoning as 003/005/006.

ALTER TABLE gold.match_players
    ADD COLUMN IF NOT EXISTS progressive_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS progressive_carries NUMERIC,
    ADD COLUMN IF NOT EXISTS progressive_distance NUMERIC,
    ADD COLUMN IF NOT EXISTS pressured_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS pressured_pass_accuracy NUMERIC,
    ADD COLUMN IF NOT EXISTS total_long_balls NUMERIC,
    ADD COLUMN IF NOT EXISTS accurate_long_balls NUMERIC,
    ADD COLUMN IF NOT EXISTS long_pass_accuracy NUMERIC;

ALTER TABLE gold.players_agg
    ADD COLUMN IF NOT EXISTS progressive_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS progressive_carries NUMERIC,
    ADD COLUMN IF NOT EXISTS progressive_distance NUMERIC,
    ADD COLUMN IF NOT EXISTS pressured_passes NUMERIC,
    ADD COLUMN IF NOT EXISTS pressured_pass_accuracy NUMERIC,
    ADD COLUMN IF NOT EXISTS total_long_balls NUMERIC,
    ADD COLUMN IF NOT EXISTS accurate_long_balls NUMERIC,
    ADD COLUMN IF NOT EXISTS long_pass_accuracy NUMERIC;
