-- Rollback of 005_statsbomb_per90_metrics.sql.

ALTER TABLE gold.match_players
    DROP COLUMN IF EXISTS passes,
    DROP COLUMN IF EXISTS accurate_passes,
    DROP COLUMN IF EXISTS key_passes,
    DROP COLUMN IF EXISTS duels_won,
    DROP COLUMN IF EXISTS successful_dribbles,
    DROP COLUMN IF EXISTS tackles,
    DROP COLUMN IF EXISTS interceptions,
    DROP COLUMN IF EXISTS clearances,
    DROP COLUMN IF EXISTS recoveries,
    DROP COLUMN IF EXISTS saves,
    DROP COLUMN IF EXISTS pressures,
    DROP COLUMN IF EXISTS counterpressures;

ALTER TABLE gold.players_agg
    DROP COLUMN IF EXISTS passes,
    DROP COLUMN IF EXISTS accurate_passes,
    DROP COLUMN IF EXISTS pass_accuracy,
    DROP COLUMN IF EXISTS key_passes,
    DROP COLUMN IF EXISTS duels_won,
    DROP COLUMN IF EXISTS successful_dribbles,
    DROP COLUMN IF EXISTS tackles,
    DROP COLUMN IF EXISTS interceptions,
    DROP COLUMN IF EXISTS clearances,
    DROP COLUMN IF EXISTS recoveries,
    DROP COLUMN IF EXISTS saves,
    DROP COLUMN IF EXISTS pressures,
    DROP COLUMN IF EXISTS counterpressures;
