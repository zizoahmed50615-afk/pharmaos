-- Reverse of 20261219000400_till_lan_access_authority: the constraint did not exist before,
-- so the reverse removes it rather than restoring an earlier definition.
ALTER TABLE installation_state DROP CONSTRAINT IF EXISTS chk_installation_state_till_lan_access;
