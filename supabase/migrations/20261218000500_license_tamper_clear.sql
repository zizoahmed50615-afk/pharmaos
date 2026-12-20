-- 20261218000400_license_tamper_clear.sql
--
-- Recovery from a tamper flag, deliberately and on the record.
--
-- Today the only way out of `tamper` is a vendor-issued higher-numbered licence,
-- which makes a pharmacy's recovery a phone call to the owner. That is a support
-- cost for him and a stuck device for them.
--
-- It cannot be automatic. An existing test (test_tamper_then_new_file_heals_reseal)
-- proves that clearing the flag on a re-activation of the device's own licence lets a
-- device that rolled its clock back launder the rollback: at that point in the code a
-- keystore failure and a rollback are indistinguishable. So the clearance is a
-- PERSON's act, with their password, their reason, and a row that says both.
--
-- The three columns are that record. They are not a history - the audit log holds
-- every clearance - they are the answer to "was this device cleared, by whom, and
-- why", on the row the licence screen already reads.

ALTER TABLE license_state
    ADD COLUMN IF NOT EXISTS tamper_cleared_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS tamper_cleared_by UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS tamper_clear_reason TEXT;

-- A clearance that cannot name a reason is not a clearance, it is a shrug.
ALTER TABLE license_state
    DROP CONSTRAINT IF EXISTS chk_license_tamper_clear_reason;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_tamper_clear_reason CHECK (
        tamper_cleared_at IS NULL
        OR (tamper_cleared_by IS NOT NULL AND length(btrim(coalesce(tamper_clear_reason, ''))) > 0)
    );

COMMENT ON COLUMN license_state.tamper_cleared_at IS
    'When a person cleared a tamper flag (20261218000400). NULL means never cleared.';
COMMENT ON COLUMN license_state.tamper_clear_reason IS
    'Why they cleared it. Required with the timestamp: the audit row carries the same words.';
