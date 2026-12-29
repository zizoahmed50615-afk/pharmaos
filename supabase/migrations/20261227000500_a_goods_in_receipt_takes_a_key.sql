-- 20261227000500 — a goods-in receipt takes a retry key
--
-- WHAT THIS ANSWERS. POST /inventory/receive adds stock and, when the operator typed one, SETS the
-- batch's purchase price (decision D53). It carried no key anywhere in the path: routers/inventory.py
-- passed the body to services/inventory_service.py receive_stock, which took none. A double-click or a
-- retry after a response that never arrived received the same delivery twice - the batch quantity
-- doubled and, with a purchase price, so did the money the reports believe was spent.
--
-- AND THE CLIENT HAS BEEN SENDING A KEY ALL ALONG: apiFetch attaches an Idempotency-Key to every
-- mutating request, so this endpoint received a key and threw it away. The same shape was found on
-- supplier payments (20261227000400) and fixed there first.
--
-- The key is OPTIONAL here, and that is deliberate rather than a weaker rule: services/idempotency.py
-- says a goods-in accepts a key because the desktop receive screen sends none today, and making it
-- required would turn every receipt from the app into a 400 the day the header was plumbed through.
-- A request without a key behaves exactly as it did before this migration; a request WITH one is
-- answered from the row it already produced.
--
-- Same shape as 20261212000700, deliberately: key and fingerprint on the row they protect, and a
-- partial unique index per (branch, created_by, key), so rows written before this migration and
-- internal callers that pass no key never collide. medication_batches carries created_by through
-- MandatoryColumnsMixin, so the scope matches the other six tables exactly.

ALTER TABLE medication_batches
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);

CREATE UNIQUE INDEX IF NOT EXISTS uq_medication_batches_idempotency_key
    ON medication_batches (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
