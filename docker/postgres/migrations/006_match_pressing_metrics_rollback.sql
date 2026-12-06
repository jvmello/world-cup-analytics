-- Rollback of 006_match_pressing_metrics.sql.

ALTER TABLE gold.matches
    DROP COLUMN IF EXISTS home_high_turnovers,
    DROP COLUMN IF EXISTS away_high_turnovers,
    DROP COLUMN IF EXISTS home_passes_under_pressure,
    DROP COLUMN IF EXISTS away_passes_under_pressure,
    DROP COLUMN IF EXISTS home_passes_under_pressure_completed,
    DROP COLUMN IF EXISTS away_passes_under_pressure_completed,
    DROP COLUMN IF EXISTS home_ppda,
    DROP COLUMN IF EXISTS away_ppda;
