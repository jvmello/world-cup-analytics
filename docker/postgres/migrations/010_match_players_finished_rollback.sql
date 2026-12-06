-- Rollback of 010_match_players_finished.sql.

ALTER TABLE gold.match_players
    DROP COLUMN IF EXISTS finished_match;
