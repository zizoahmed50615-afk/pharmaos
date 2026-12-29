-- 20261226000200_eda_dispense_reversal.sql
-- EDA dispense REVERSAL: a returned pack must undo its dispense, or say why it
-- cannot.
--
-- A dispense event records what the patient received. When the pack comes back,
-- that record is no longer true: left standing, the pharmacy's EPTTS account
-- says a medicine went out that did not. So a return can now name the pack
-- serials it takes back, and each named pack enqueues a `return` event that
-- points at the dispense event it reverses.
--
-- The honest half matters as much as the reversal: a return that names no
-- serial cannot know WHICH physical pack came back, so it reverses nothing and
-- records that fact with a reason. That is why `tt_dispense_log` grows a
-- reversal verdict — `reversed`, `partial`, `unreversible` — instead of the
-- absence of a reversal looking the same as a clean one.
--
-- No EDA file is produced here either; a return is reported the same way a
-- dispense is, as an event through the adapter, and stays pending until the
-- reporting path is enabled and the site is registered.

-- 1) `return` becomes a reportable event type.
ALTER TABLE tt_events DROP CONSTRAINT chk_tt_event_type;
ALTER TABLE tt_events ADD CONSTRAINT chk_tt_event_type CHECK (
    event_type IN ('receive', 'dispense', 'destroy', 'import', 'return')
);

-- The dispense event this one undoes. NULL on every other event type.
ALTER TABLE tt_events
    ADD COLUMN reverses_event_id UUID REFERENCES tt_events(id);

COMMENT ON COLUMN tt_events.reverses_event_id IS
    'For a return event: the dispense event it reverses. NULL otherwise.';

-- One reversal per dispense: a pack cannot be taken back twice.
CREATE UNIQUE INDEX uq_tt_events_reverses
    ON tt_events (reverses_event_id)
    WHERE reverses_event_id IS NOT NULL AND NOT is_deleted;

-- 2) The dispense log gains the reversal verdict, so "returned" and "returned
--    and could not be reversed" are different rows rather than the same silence.
ALTER TABLE tt_dispense_log
    ADD COLUMN quantity_returned INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN reversal_status VARCHAR(20) NOT NULL DEFAULT 'none',
    ADD COLUMN reversal_reason TEXT;

COMMENT ON COLUMN tt_dispense_log.reversal_status IS
    'none | reversed | partial | unreversible. `unreversible` means units came '
    'back with no pack serial named, so the dispense event still stands.';

ALTER TABLE tt_dispense_log ADD CONSTRAINT chk_tt_dispense_log_reversal CHECK (
    reversal_status IN ('none', 'reversed', 'partial', 'unreversible')
);
ALTER TABLE tt_dispense_log ADD CONSTRAINT chk_tt_dispense_log_returned CHECK (
    quantity_returned >= 0 AND quantity_returned <= quantity_dispensed
);

CREATE INDEX idx_tt_dispense_log_unreversed
    ON tt_dispense_log (branch_id, reversal_status)
    WHERE reversal_status IN ('partial', 'unreversible') AND NOT is_deleted;
