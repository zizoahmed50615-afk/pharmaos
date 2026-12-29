-- THE CLOCK CHAIN GAINS THE ONE EVENT THE WINDOW IS BUILT ON: a correction the device granted
-- itself after its clock came back.
--
-- The defect it answers, measured 2026-12-27: a device whose clock jumps past the licence term has
-- no route back to selling. The mark is folded forward on every boot (high_water := max(old, now)),
-- so one wrong clock - a dead CMOS battery, a failed time sync, a year typed once - leaves the
-- device in clock_ahead until a new licence file arrives, which can be a day.
--
-- The window that answers it is granted at most once per rolling 365 days, and the budget has to be
-- counted from something a backup cannot restore away. A state row is exactly the thing a restore
-- rewrites; the chain is not, and it already refuses to verify when a row is removed. So each grant
-- writes one row here, and the next grant reads them back.
--
-- event_type is a closed CHECK and a closed Literal (licensing/event.py); both are extended in the
-- same commit, and tests/licensing/test_device_binding.py reads the newest migration that defines
-- the CHECK so the two cannot drift.
ALTER TABLE license_clock_events DROP CONSTRAINT IF EXISTS chk_license_clock_event_type;
ALTER TABLE license_clock_events ADD CONSTRAINT chk_license_clock_event_type CHECK (
    event_type IN (
        'boot_seen', 'rollback_detected', 'source_regression',
        'activation', 'state_changed', 'device_mismatch', 'clock_correction'
    )
);
