-- Rollback of 008_match_events_period.sql.

ALTER TABLE gold.match_events
    DROP COLUMN IF EXISTS period;
