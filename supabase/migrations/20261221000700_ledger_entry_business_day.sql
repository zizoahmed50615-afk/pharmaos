-- A customer ledger entry has no document to inherit a day from.
--
-- Payments join to the invoice or the credit note they settle, and a cash movement joins to
-- the drawer session it belongs to - so those two read the parent's recorded business_day
-- instead of carrying a copy. A ledger entry does not always have a parent: a collection on
-- account settles no single invoice, and an opening balance settles nothing at all. A row with
-- no parent document has no day to inherit, so it records its own, for the same reason the
-- documents do: the day is a fact about the row, recorded when it is written, never recomputed
-- later from a clock that may have moved.

-- The ledger is append-only too (a trigger refuses UPDATE), so the backfill steps around it
-- the same way 20261221000600 does: USER triggers off for the duration, back on inside this
-- transaction, and nothing half-filled if it fails. See docs/known-fragilities.md.
-- The window is the transaction: ALTER TABLE takes ACCESS EXCLUSIVE and holds it to commit,
-- so no second connection can write a ledger row while this backfill runs.
ALTER TABLE customer_ledger_entries DISABLE TRIGGER USER;
ALTER TABLE customer_ledger_entries ADD COLUMN IF NOT EXISTS business_day date;
UPDATE customer_ledger_entries
   SET business_day = (created_at AT TIME ZONE current_setting('TimeZone'))::date
 WHERE business_day IS NULL;
ALTER TABLE customer_ledger_entries ALTER COLUMN business_day SET NOT NULL;
ALTER TABLE customer_ledger_entries ENABLE TRIGGER USER;

CREATE INDEX IF NOT EXISTS ix_customer_ledger_entries_branch_business_day
    ON customer_ledger_entries (branch_id, business_day);
