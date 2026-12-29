-- Down for 20261227000500: drop the retry key from goods-in receipts.
DROP INDEX IF EXISTS uq_medication_batches_idempotency_key;
ALTER TABLE medication_batches
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;
