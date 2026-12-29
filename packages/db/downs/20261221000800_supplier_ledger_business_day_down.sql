-- Down for 20261221000800_supplier_ledger_business_day.
--
-- Same shape as the customer-side down: the index and the column go, the append-only
-- trigger was re-enabled by the up migration and is not touched here.
DROP INDEX IF EXISTS ix_supplier_ledger_entries_branch_business_day;
ALTER TABLE supplier_ledger_entries DROP COLUMN IF EXISTS business_day;
