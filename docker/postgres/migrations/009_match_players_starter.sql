-- Adds is_starter to gold.match_players — whether the player's first
-- lineup stint has start_reason == "Starting XI" (StatsBomb's own raw
-- lineup field, already passed through unmodified by
-- src/statsbomb/silver.py::build_silver_lineups, just never read before
-- now). Lets the frontend cap the pass network at the real starting XI
-- instead of an arbitrary "14 most involved players" fallback.
-- src/gold_schema.py's SCHEMA_STATEMENTS only runs `CREATE TABLE IF NOT
-- EXISTS`, so it never alters gold.match_players once it already exists —
-- this ADD COLUMN IF NOT EXISTS is what actually applies it, same
-- reasoning as 003/005/006/007.

ALTER TABLE gold.match_players
    ADD COLUMN IF NOT EXISTS is_starter BOOLEAN;
