-- Manual inverse of 20261226001500_eda_dispense_reversal.sql.
--
-- In reverse order of the up: the added columns and their constraints, the unique index that pairs a
-- return with the dispense it undoes, and last the event-type check put back to the set it had
-- before "return" existed.
--
-- THE CHECK GOES BACK FIRST AND THE COLUMN SECOND, in the same order the up built them: a row that
-- carries a reverses_event_id would violate the narrowed check, so the column must be gone before
-- the constraint can be re-imposed. If any return event exists, the narrowed check refuses this
-- migration - which is correct: a rollback cannot silently turn recorded returns into rows the
-- schema forbids. That failure is the signal to export them first.
DROP INDEX IF EXISTS idx_tt_dispense_log_unreversed;
ALTER TABLE tt_dispense_log DROP CONSTRAINT IF EXISTS chk_tt_dispense_log_returned;
ALTER TABLE tt_dispense_log DROP CONSTRAINT IF EXISTS chk_tt_dispense_log_reversal;
ALTER TABLE tt_dispense_log DROP COLUMN IF EXISTS reversal_reason;
ALTER TABLE tt_dispense_log DROP COLUMN IF EXISTS reversal_status;
ALTER TABLE tt_dispense_log DROP COLUMN IF EXISTS quantity_returned;
DROP INDEX IF EXISTS uq_tt_events_reverses;
ALTER TABLE tt_events DROP COLUMN IF EXISTS reverses_event_id;
ALTER TABLE tt_events DROP CONSTRAINT IF EXISTS chk_tt_event_type;
-- THE SET IT HAD BEFORE THIS MIGRATION, taken from the migration that created it
-- (20260711002400_tt_events.sql), not from memory: 'return' is the value this down removes, and a
-- narrowed check that guessed would either forbid a legal event or admit one nothing writes.
ALTER TABLE tt_events ADD CONSTRAINT chk_tt_event_type CHECK (
    event_type IN ('receive', 'dispense', 'destroy', 'import')
);
