-- Back to the six types the chain knew before the correction window. A row of the new type would
-- fail this CHECK, so the down is only run on a database that never granted one - which is what a
-- down is for.
ALTER TABLE license_clock_events DROP CONSTRAINT IF EXISTS chk_license_clock_event_type;
ALTER TABLE license_clock_events ADD CONSTRAINT chk_license_clock_event_type CHECK (
    event_type IN (
        'boot_seen', 'rollback_detected', 'source_regression',
        'activation', 'state_changed', 'device_mismatch'
    )
);
