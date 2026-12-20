-- Down for 20261212000800_collection_idempotency_keys.sql
DROP INDEX IF EXISTS uq_customer_ledger_entries_idempotency_key;
ALTER TABLE customer_ledger_entries
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;

-- Restores 20261212000700's shape on payments.
ALTER TABLE payments
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_idempotency_key
    ON payments (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
