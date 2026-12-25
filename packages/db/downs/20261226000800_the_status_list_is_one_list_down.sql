-- The old constraint refuses 'clock_key_unavailable'; a row holding it has to move first.
UPDATE license_state SET status = 'key_lost' WHERE status = 'clock_key_unavailable';

ALTER TABLE license_state
    DROP CONSTRAINT chk_license_state_status;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_state_status CHECK (status IN (
        'unlicensed', 'active', 'grace', 'read_only', 'revoked',
        'clock_error', 'key_lost', 'error', 'tamper'));
