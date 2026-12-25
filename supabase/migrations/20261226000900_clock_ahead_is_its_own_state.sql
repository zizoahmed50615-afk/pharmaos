-- A CLOCK THAT WAS SET FORWARD ONCE IS NOT A TAMPER, AND ITS CURE NEEDS A DATE.
--
-- The clock rule catches two different things with one comparison: a rewritten history (the
-- chain does not verify - a tamper) and a device whose clock was ahead once and has come back
-- (nobody touched the history). The second answered `tamper`, set the durable flag, and had no
-- route back to selling.
--
-- It is its own state now, and the state carries WHEN it was seen. The word alone is cured by
-- nothing; the word without an observation is cured by any licence file at all, which is the
-- downgrade path the cure's own negatives exist to close.
ALTER TABLE license_state
    ADD COLUMN IF NOT EXISTS clock_ahead_observed_at timestamptz;

ALTER TABLE license_state
    DROP CONSTRAINT chk_license_state_status;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_state_status CHECK (status IN (
        'unlicensed', 'active', 'grace', 'read_only', 'revoked', 'clock_error', 'key_lost', 'error', 'tamper', 'clock_key_unavailable', 'clock_ahead'));
