-- 20261227000600 — a manual stock adjustment takes a retry key
--
-- WHAT THIS ANSWERS. POST /inventory/batches/{id}/adjust applies a quantity delta with a reason and
-- writes one stock_movements row. It carried no key, so a double-click or a retry after a response
-- that never arrived applied the SAME delta twice: ten damaged units become twenty off the shelf, and
-- the movement report has two rows for one event. The client has been sending an Idempotency-Key on
-- every mutating request since e0e1f568; this route received it and threw it away.
--
-- THE MOVEMENT IS THE EFFECT, so the key lives on stock_movements rather than on the batch: a batch
-- receives many movements, and a key on the batch would refuse the second legitimate adjustment
-- forever. The unique index is partial and scoped per (branch, created_by, key), the same shape as
-- 20261212000700 and 20261227000500, so rows written before this migration and internal callers that
-- pass no key never collide.
--
-- stock_movements is append-only (a trigger refuses UPDATE and DELETE), so a key written here cannot
-- be rewritten afterwards. That is the property this needs: a retry finds the movement it made.

ALTER TABLE stock_movements
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);

CREATE UNIQUE INDEX IF NOT EXISTS uq_stock_movements_idempotency_key
    ON stock_movements (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
