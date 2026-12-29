-- 20261212000800 — the collection key belongs on the ledger entry, not on payments
--
-- 20261212000700 put the retry pair on `payments`. That was the wrong table for
-- the one movement that needed it: a debt collection books a
-- `customer_ledger_entries` row (entry_type='collection'), and a sale/return
-- payment is already covered by the key on the invoice or the credit note it
-- belongs to. So the columns would have sat NULL forever on payments while the
-- movement they were meant to protect had none.
--
-- Drops them from payments and adds the same pair, with the same partial unique
-- index shape, to customer_ledger_entries.

DROP INDEX IF EXISTS uq_payments_idempotency_key;
ALTER TABLE payments
    DROP COLUMN IF EXISTS idempotency_key,  -- allow-destructive: the pair moves to customer_ledger_entries in the same migration
    DROP COLUMN IF EXISTS idempotency_fingerprint;  -- allow-destructive: the pair moves to customer_ledger_entries in the same migration

ALTER TABLE customer_ledger_entries
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_ledger_entries_idempotency_key
    ON customer_ledger_entries (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
