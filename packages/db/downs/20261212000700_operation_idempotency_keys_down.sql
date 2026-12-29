-- Down for 20261212000700_operation_idempotency_keys.sql
DROP INDEX IF EXISTS uq_payments_idempotency_key;
ALTER TABLE payments
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;

DROP INDEX IF EXISTS uq_expenses_idempotency_key;
ALTER TABLE expenses
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;

DROP INDEX IF EXISTS uq_cash_movements_idempotency_key;
ALTER TABLE cash_movements
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;

DROP INDEX IF EXISTS uq_parked_sales_idempotency_key;
ALTER TABLE parked_sales
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;

DROP INDEX IF EXISTS uq_exchanges_idempotency_key;
ALTER TABLE exchanges
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;

DROP INDEX IF EXISTS uq_returns_idempotency_key;
ALTER TABLE returns
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS idempotency_fingerprint;
