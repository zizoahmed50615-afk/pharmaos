-- The supplier side records its day too, for the same reason as the customer side.
--
-- A payable reported on a different day than the purchase that created it is the same
-- lie as a payment split from its invoice. Where the row has a parent document (a
-- purchase return, a purchase invoice) the day is the parent's; where it has none (a
-- payment on account, an opening balance) it is the day the row was written.
--
-- The ledger is append-only, so the backfill steps around the guard the way
-- 20261221000600 documents: USER triggers off for the duration, back on inside this
-- transaction (see docs/known-fragilities.md). The window is the transaction: ALTER TABLE
-- takes ACCESS EXCLUSIVE and holds it to commit, so no second connection writes a ledger row
-- while the backfill runs.

ALTER TABLE supplier_ledger_entries DISABLE TRIGGER USER;
ALTER TABLE supplier_ledger_entries ADD COLUMN IF NOT EXISTS business_day date;
UPDATE supplier_ledger_entries
   SET business_day = (created_at AT TIME ZONE current_setting('TimeZone'))::date
 WHERE business_day IS NULL;
ALTER TABLE supplier_ledger_entries ALTER COLUMN business_day SET NOT NULL;
ALTER TABLE supplier_ledger_entries ENABLE TRIGGER USER;

CREATE INDEX IF NOT EXISTS ix_supplier_ledger_entries_branch_business_day
    ON supplier_ledger_entries (branch_id, business_day);
