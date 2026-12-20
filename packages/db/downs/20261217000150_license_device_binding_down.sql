-- 20261217000100_license_device_binding_down.sql
-- Reverse of the device-binding migration. Dropping the column loses the window
-- anchor, so a mismatched installation would start a fresh window on the next
-- boot; the chain event stays and is what support reads either way.

ALTER TABLE license_clock_events DROP CONSTRAINT IF EXISTS chk_license_clock_event_type;
ALTER TABLE license_clock_events ADD CONSTRAINT chk_license_clock_event_type CHECK (
    event_type IN (
        'boot_seen', 'rollback_detected', 'source_regression',
        'activation', 'state_changed'
    )
);

ALTER TABLE license_state DROP COLUMN IF EXISTS device_mismatch_since;
