-- Down for 20261227000600: drop the retry key from manual stock adjustments.
DROP INDEX IF EXISTS uq_stock_movements_idempotency_key;
ALTER TABLE stock_movements
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;
