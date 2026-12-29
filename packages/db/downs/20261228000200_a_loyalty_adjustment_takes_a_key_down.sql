-- 20261228000200 — down: the loyalty adjustment keeps no retry key
--
-- The index goes before the columns it covers. Nothing is lost that the application needs: the two
-- columns are NULL for every row written before this migration, and the fingerprint is a digest of a
-- request that has already been answered, not a record of it. Re-applying the up migration restores
-- the pair and the index; a row that carried a key keeps it in the table's history only until this
-- runs, which is the point of a down.

DROP INDEX IF EXISTS uq_loyalty_transactions_idempotency_key;

ALTER TABLE loyalty_transactions
    DROP COLUMN IF EXISTS idempotency_fingerprint,
    DROP COLUMN IF EXISTS idempotency_key;
