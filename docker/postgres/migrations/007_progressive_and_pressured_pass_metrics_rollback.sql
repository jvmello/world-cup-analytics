-- Rollback of 007_progressive_and_pressured_pass_metrics.sql.

ALTER TABLE gold.match_players
    DROP COLUMN IF EXISTS progressive_passes,
    DROP COLUMN IF EXISTS progressive_carries,
    DROP COLUMN IF EXISTS progressive_distance,
    DROP COLUMN IF EXISTS pressured_passes,
    DROP COLUMN IF EXISTS pressured_pass_accuracy,
    DROP COLUMN IF EXISTS total_long_balls,
    DROP COLUMN IF EXISTS accurate_long_balls,
    DROP COLUMN IF EXISTS long_pass_accuracy;

ALTER TABLE gold.players_agg
    DROP COLUMN IF EXISTS progressive_passes,
    DROP COLUMN IF EXISTS progressive_carries,
    DROP COLUMN IF EXISTS progressive_distance,
    DROP COLUMN IF EXISTS pressured_passes,
    DROP COLUMN IF EXISTS pressured_pass_accuracy,
    DROP COLUMN IF EXISTS total_long_balls,
    DROP COLUMN IF EXISTS accurate_long_balls,
    DROP COLUMN IF EXISTS long_pass_accuracy;
