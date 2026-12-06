-- Rollback of 009_match_players_starter.sql.

ALTER TABLE gold.match_players
    DROP COLUMN IF EXISTS is_starter;
