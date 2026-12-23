DROP INDEX IF EXISTS ux_customer_ledger_entries_seq;
ALTER TABLE customer_ledger_entries ALTER COLUMN seq DROP DEFAULT;
ALTER TABLE customer_ledger_entries DROP COLUMN IF EXISTS seq;
DROP SEQUENCE IF EXISTS customer_ledger_entries_seq;
