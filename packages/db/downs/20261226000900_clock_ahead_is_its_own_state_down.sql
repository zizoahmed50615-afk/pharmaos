-- A row holding 'clock_ahead' has to move before the old constraint goes back on. It moves to
-- 'tamper', the word this state answered before it existed.
UPDATE license_state SET status = 'tamper' WHERE status = 'clock_ahead';

ALTER TABLE license_state
    DROP CONSTRAINT chk_license_state_status;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_state_status CHECK (status IN (
        'unlicensed', 'active', 'grace', 'read_only', 'revoked',
        'clock_error', 'key_lost', 'error', 'tamper', 'clock_key_unavailable'));

ALTER TABLE license_state
    DROP COLUMN IF EXISTS clock_ahead_observed_at;
