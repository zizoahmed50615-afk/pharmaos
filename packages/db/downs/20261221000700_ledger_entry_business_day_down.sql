-- Down for 20261221000700_ledger_entry_business_day.
--
-- Drops the index and the column the up migration added to the customer ledger. The
-- append-only trigger was re-enabled inside the up migration's own transaction, so it is
-- untouched here; the entries and their created_at stay as they are.
DROP INDEX IF EXISTS ix_customer_ledger_entries_branch_business_day;
ALTER TABLE customer_ledger_entries DROP COLUMN IF EXISTS business_day;
