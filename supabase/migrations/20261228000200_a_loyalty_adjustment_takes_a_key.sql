-- 20261228000200 — a manual loyalty adjustment takes a retry key
--
-- WHAT THIS ANSWERS. POST /customers/{id}/loyalty applies a points delta with a reason and appends
-- one loyalty_transactions row. It carried no key, so a double-click or a retry after a response that
-- never arrived applied the SAME delta twice: 120 points became 240 on the books, and the customer's
-- history carried two rows for one act. Measured on the API on 28 Dec 2026: the retry answered 200
-- with the doubled balance. The client has been sending an Idempotency-Key on every mutating request
-- since e0e1f568; this route received it and threw it away.
--
-- THE LEDGER ROW IS THE EFFECT, so the key lives on loyalty_transactions rather than on the customer:
-- a customer has many adjustments, and a key on the customer row would refuse the second legitimate
-- adjustment forever. Same shape as 20261227000600 (a stock adjustment) and 20261227000500 (a
-- goods-in receipt), with one column different: a loyalty adjustment belongs to a customer, not to a
-- branch, so the partial unique index is (customer_id, created_by, key). Rows written before this
-- migration and callers that pass no key never collide, because the index is partial.
--
-- WHAT A RETRY FINDS. The row it already wrote, with its fingerprint; a matching fingerprint returns
-- the customer unchanged, a different one is a 409 naming the key. The lookup is scoped by
-- customer_id, so two customers adjusted by the same person with the same string are two attempts at
-- two documents, which is what a key identifies.

ALTER TABLE loyalty_transactions
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS idempotency_fingerprint VARCHAR(64);

CREATE UNIQUE INDEX IF NOT EXISTS uq_loyalty_transactions_idempotency_key
    ON loyalty_transactions (customer_id, created_by, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
