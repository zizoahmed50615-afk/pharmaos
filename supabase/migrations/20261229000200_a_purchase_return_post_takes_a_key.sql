-- 20261229000200 — posting a purchase return keeps the client's retry key
--
-- WHAT THIS ANSWERS. POST /purchases/returns/{id}/post is one of three money routes that received
-- an Idempotency-Key on every request and threw it away. The client attaches one to every mutating
-- request (apps/web/src/lib/api.ts), so the header was on the wire and nothing read it.
--
-- The money was already safe: `purchase_return_service.post` answers a repeat with a named 409 and
-- writes nothing a second time. What was NOT safe is the ANSWER. A client whose response was lost
-- retries and is told "This return was posted already ... there is nothing to retry" - an error for
-- an operation that succeeded. A screen that shows that error offers the manager a way to stage the
-- return again by hand, which is the mistake the guard exists to prevent.
--
-- Same shape as 20261227000400 (supplier payments) and 20261227000600 (stock adjustments): the key
-- and the fingerprint live on the row they protect, so a replay is answered from the document
-- itself. No partial unique index here, and that is deliberate rather than forgotten: the document
-- is already named in the path, so one key can only ever reach one return, and the row's own
-- `FOR UPDATE` serialises two concurrent posts of it.

ALTER TABLE purchase_returns
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
