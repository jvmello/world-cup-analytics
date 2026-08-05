-- Adds `period` to gold.match_events (StatsBomb parity redesign phase E1) —
-- needed to split "Visão geral da partida" team stats by half (1º/2º tempo).
-- src/gold_schema.py's SCHEMA_STATEMENTS only runs `CREATE TABLE IF NOT
-- EXISTS`, so it never alters gold.match_events once it already exists —
-- this ADD COLUMN IF NOT EXISTS is what actually applies it, same reasoning
-- as 003/005/006/007.

ALTER TABLE gold.match_events
    ADD COLUMN IF NOT EXISTS period INTEGER;
