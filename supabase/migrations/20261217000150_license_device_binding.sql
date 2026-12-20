-- 20261217000100_license_device_binding.sql
-- Device binding after activation, not only at it.
--
-- Activation compared the licence hwid to the machine's and refused a mismatch
-- (E-LIC-004, licensing/activation.py). Boot evaluation did not: it verified the
-- signature, the clock chain and the external stores, then copied payload.hwid
-- into the row. A copied database + keystore + %PROGRAMDATA% store therefore
-- presented a licence that verified on different hardware, and one licence could
-- run two pharmacies.
--
-- The rule now (licensing/device_binding.py, argued in docs/licence-device-binding.md):
--   * match  -> nothing changes;
--   * mismatch -> the installation keeps working for a bounded window while a new
--     file travels, then read_only (read/export/backup keep working, so the
--     pharmacy's own records are never hostage);
--   * unknown (the collector could not read this machine) -> NOT a mismatch and
--     refuses nothing, because a sale must not stop because our identity
--     collection did.
--
-- device_mismatch_since is the window's anchor: the first boot that saw a
-- mismatch. It is cleared only by activating a file for this machine.

ALTER TABLE license_state
    ADD COLUMN IF NOT EXISTS device_mismatch_since TIMESTAMPTZ;

COMMENT ON COLUMN license_state.device_mismatch_since IS
    'First boot on which the installed licence did not match this machine''s '
    'hardware identity. NULL = matches, or the identity could not be read. '
    'licensing/device_binding.py owns the window rule.';

-- The clock chain gains one event type: the first sighting of a mismatch on this
-- installation. It is the record a copy cannot quietly drop without the chain
-- failing verification, which is what lets support tell "the board was replaced"
-- from "somebody copied the folder" by date rather than by story.
ALTER TABLE license_clock_events DROP CONSTRAINT IF EXISTS chk_license_clock_event_type;
ALTER TABLE license_clock_events ADD CONSTRAINT chk_license_clock_event_type CHECK (
    event_type IN (
        'boot_seen', 'rollback_detected', 'source_regression',
        'activation', 'state_changed', 'device_mismatch'
    )
);
