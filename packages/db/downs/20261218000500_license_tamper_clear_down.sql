-- Reverse of 20261218000500_license_tamper_clear.
ALTER TABLE license_state DROP CONSTRAINT IF EXISTS chk_license_tamper_clear_reason;
ALTER TABLE license_state DROP COLUMN IF EXISTS tamper_clear_reason;
ALTER TABLE license_state DROP COLUMN IF EXISTS tamper_cleared_by;
ALTER TABLE license_state DROP COLUMN IF EXISTS tamper_cleared_at;
