-- Adds team-level pressing metrics (high turnovers, passes under pressure,
-- PPDA) to gold.matches — computed once at StatsBomb build time in
-- src/statsbomb/serving.py::build_match_rows from raw event locations that
-- silver.py already captures. src/gold_schema.py's SCHEMA_STATEMENTS only
-- runs `CREATE TABLE IF NOT EXISTS`, so it never alters gold.matches once
-- it already exists — these ADD COLUMN IF NOT EXISTS statements are what
-- actually apply the new columns here, same reasoning as 003/005.

ALTER TABLE gold.matches
    ADD COLUMN IF NOT EXISTS home_high_turnovers INTEGER,
    ADD COLUMN IF NOT EXISTS away_high_turnovers INTEGER,
    ADD COLUMN IF NOT EXISTS home_passes_under_pressure INTEGER,
    ADD COLUMN IF NOT EXISTS away_passes_under_pressure INTEGER,
    ADD COLUMN IF NOT EXISTS home_passes_under_pressure_completed INTEGER,
    ADD COLUMN IF NOT EXISTS away_passes_under_pressure_completed INTEGER,
    ADD COLUMN IF NOT EXISTS home_ppda NUMERIC,
    ADD COLUMN IF NOT EXISTS away_ppda NUMERIC;
