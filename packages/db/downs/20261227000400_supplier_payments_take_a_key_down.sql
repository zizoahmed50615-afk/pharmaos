-- The inverse of 20261227000400: the index first, then the columns it covers.
DROP INDEX IF EXISTS uq_supplier_ledger_entries_idempotency_key;

ALTER TABLE supplier_ledger_entries
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;
