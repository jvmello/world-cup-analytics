-- Adds finished_match to gold.match_players — whether the player's LAST
-- lineup stint has no `to` (StatsBomb marks a stint still active at the
-- final whistle this way), i.e. whether they were on the pitch at the
-- end, not substituted/sent off before it. Paired with is_starter (see
-- 009_match_players_starter.sql), lets the frontend build a "final XI"
-- pass network that swaps a substituted-off starter for whoever replaced
-- them, instead of a raw top-N-by-pass-volume cutoff.
-- src/gold_schema.py's SCHEMA_STATEMENTS only runs `CREATE TABLE IF NOT
-- EXISTS`, so it never alters gold.match_players once it already exists —
-- this ADD COLUMN IF NOT EXISTS is what actually applies it, same
-- reasoning as 003/005/006/007/009.

ALTER TABLE gold.match_players
    ADD COLUMN IF NOT EXISTS finished_match BOOLEAN;
