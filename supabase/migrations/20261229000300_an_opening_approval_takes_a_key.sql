-- 20261229000300 — approving an opening balance keeps the client's retry key
--
-- The second of the three money routes that received an Idempotency-Key and threw it away. The
-- ledger entries post once and a repeat is a named 409, so the money was safe; the ANSWER was not.
-- A client whose response was lost retried into "This opening balance was approved at ... there is
-- nothing to retry", an error for an operation that succeeded.
--
-- Same shape as 20261229000200 (purchase returns), 20261227000400 (supplier payments) and
-- 20261227000600 (stock adjustments): the key and the fingerprint live on the row they protect, so
-- a replay is answered from the document. No partial unique index: the document is named in the
-- path and the row's FOR UPDATE serialises two concurrent approvals of it.

ALTER TABLE opening_balances
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);
