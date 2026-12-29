-- 20261229000200 — down: a purchase-return post keeps no retry key
--
-- The pair records a request that has already been answered, not the return itself: dropping it
-- loses the ability to answer a retry, never a posted document, a stock movement or a ledger entry.
--
-- The guard is the honest part. A return that carries a key is one a client may still retry, and
-- dropping the key turns that retry into a 409 on an operation that already succeeded - the exact
-- defect the up migration removed. So this refuses, with the count, rather than discarding the
-- answer silently; clearing the columns first is a decision someone makes on purpose.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM purchase_returns WHERE idempotency_key IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the retry key: % purchase return(s) carry one; a client retrying one of them would be refused instead of answered', carried;
    END IF;
END $$;

ALTER TABLE purchase_returns
    DROP COLUMN IF EXISTS idempotency_fingerprint,
    DROP COLUMN IF EXISTS idempotency_key;
