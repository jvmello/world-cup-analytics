-- Rollback de 003_add_internal_id_columns.sql. Não afeta nenhuma coluna
-- que já existia antes desta migração.

ALTER TABLE gold.matches
    DROP COLUMN IF EXISTS match_internal_id,
    DROP COLUMN IF EXISTS match_key,
    DROP COLUMN IF EXISTS home_team_internal_id,
    DROP COLUMN IF EXISTS away_team_internal_id;

ALTER TABLE gold.match_players
    DROP COLUMN IF EXISTS match_internal_id,
    DROP COLUMN IF EXISTS team_internal_id,
    DROP COLUMN IF EXISTS player_internal_id;

ALTER TABLE gold.match_shots
    DROP COLUMN IF EXISTS match_internal_id,
    DROP COLUMN IF EXISTS team_internal_id,
    DROP COLUMN IF EXISTS player_internal_id;

ALTER TABLE gold.players_agg
    DROP COLUMN IF EXISTS player_internal_id,
    DROP COLUMN IF EXISTS team_internal_id;

ALTER TABLE gold.teams_agg
    DROP COLUMN IF EXISTS team_internal_id;

ALTER TABLE gold.standings
    DROP COLUMN IF EXISTS team_internal_id;
