-- 20261224000200_license_authorised_mark.sql
-- The clock chain gains one event type: an AUTHORISED high-water mark.
--
-- The dead end this closes, found by running it rather than by reading the code:
--   * a boot whose clock is ahead writes the high-water forward - into
--     license_state.high_water_utc, into the durable mirror, and into the chain as a
--     boot_seen row;
--   * the row and the mirror can be lowered by an activation (the documented cure for a
--     forward-poisoned clock), but the CHAIN cannot: it is append-only on purpose;
--   * so the poisoned boot_seen row re-raised the mark on the next boot, `now` read as
--     a rollback beyond the tolerance, and a device with a correct clock and a valid
--     licence answered `tamper` (or `read_only`) forever, with no route back.
--
-- The chain stays append-only and nothing is rewritten. Instead, an authorised
-- reactivation appends `mark_authorised`, and licensing/state.py reads the newest
-- authorised mark as the device's floor, falling back to the max high-water only when no
-- authorised mark exists. Evidence keeps saying what the clock claimed; authority says
-- what the floor is.
--
-- Only activation.record_authorised appends this type, and only from a new activation
-- that outranks every rank the device has seen. licensing/chain.py honours a
-- mark_authorised row only when the row immediately before it is an activation of the
-- same licence carrying the same mark, so a row written by any other caller lowers
-- nothing and the device stays locked.

ALTER TABLE license_clock_events DROP CONSTRAINT IF EXISTS chk_license_clock_event_type;
ALTER TABLE license_clock_events ADD CONSTRAINT chk_license_clock_event_type CHECK (
    event_type IN (
        'boot_seen', 'rollback_detected', 'source_regression',
        'activation', 'state_changed', 'device_mismatch',
        'mark_authorised'
    )
);
