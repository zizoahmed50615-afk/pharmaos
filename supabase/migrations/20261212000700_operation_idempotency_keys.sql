-- 20261212000700 — a retry key on every money/stock movement, not just sales
--
-- F-05. A sale already carries `idempotency_key` + `idempotency_fingerprint`
-- (20261204000300 / 20261204000500): a retried request returns the original
-- invoice instead of a second one. Every other movement that posts money or
-- stock was still fire-and-forget, so a double-click or a retry after a timeout
-- could refund twice, take cash out of the drawer twice, book an expense twice,
-- collect a debt twice, or park the same cart twice.
--
-- Same shape as invoices, deliberately: the key and the fingerprint live on the
-- row they protect, so a replay is answered from the document itself and the
-- provenance survives a backup/restore without a side table to rejoin.
--
-- The unique index is per (branch, actor, key) and partial — a row without a key
-- (older rows, and internal callers that pass none) never collides. created_by
-- must be set for the index to bite, which the services do for every one of
-- these movements.

ALTER TABLE returns
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_returns_idempotency_key
    ON returns (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE exchanges
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_exchanges_idempotency_key
    ON exchanges (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE parked_sales
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_parked_sales_idempotency_key
    ON parked_sales (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE cash_movements
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_movements_idempotency_key
    ON cash_movements (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE expenses
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_expenses_idempotency_key
    ON expenses (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE payments
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_idempotency_key
    ON payments (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
