-- Back to the eleven words the state table knew before the correction window. A row holding the
-- new word would fail this CHECK, so the down is only for a database that never granted one.
ALTER TABLE license_state
    DROP CONSTRAINT chk_license_state_status;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_state_status CHECK (status IN (
        'unlicensed', 'active', 'grace', 'read_only', 'revoked', 'clock_error', 'key_lost', 'error', 'tamper', 'clock_key_unavailable', 'clock_ahead'));
