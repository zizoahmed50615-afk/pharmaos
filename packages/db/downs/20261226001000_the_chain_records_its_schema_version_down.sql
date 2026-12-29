ALTER TABLE license_clock_events
    DROP CONSTRAINT IF EXISTS chk_clock_event_schema_version;

ALTER TABLE license_clock_events
    DROP COLUMN IF EXISTS schema_version;
