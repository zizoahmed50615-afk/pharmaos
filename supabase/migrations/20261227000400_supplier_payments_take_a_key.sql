-- 20261227000400 — the money paid to a distributor takes a retry key
--
-- WHAT THIS ANSWERS. POST /purchases/suppliers/{supplier_id}/payments recorded a payment with no key
-- anywhere in the path: routers/purchases.py:401 passed the body straight to
-- services/supplier_service.py:162 pay_supplier, which took no key at all and wrote the ledger row
-- through pilot_import.post_supplier_payment. A double-click, or a retry after a response that never
-- arrived, booked the same money twice - the payable fell twice and, for a cash payment, the drawer
-- was debited twice through cashier_service.record_movement.
--
-- AND THE CLIENT HAS BEEN SENDING A KEY ALL ALONG. apiFetch attaches an Idempotency-Key to every
-- mutating request (apps/web/src/lib/api.ts:119-123, since e0e1f568), so this endpoint received a key
-- and threw it away. That is a worse shape than a route with no key: a reviewer sees the header on
-- the request and stops looking for the guard.
--
-- Same shape as 20261212000700_operation_idempotency_keys.sql, deliberately: the key and the
-- fingerprint live on the row they protect, so a replay is answered from the document itself and the
-- provenance survives a backup and restore without a side table to rejoin. The index is partial, so
-- rows written before this migration, and internal callers that pass no key, never collide.
--
-- created_by must be set for the index to bite; pay_supplier passes the actor for every payment.

ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);

CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_ledger_entries_idempotency_key
    ON supplier_ledger_entries (branch_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
