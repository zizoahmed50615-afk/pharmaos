-- 20261229000300 — down: an opening-balance approval keeps no retry key
--
-- Same shape and same reasoning as 20261229000200's down: the columns record an answered request,
-- and the opening balance itself (its lines, its ledger entry) is untouched by dropping them.
--
-- The guard refuses while any balance carries a key, with the count, because dropping the key of a
-- balance a client may retry turns that retry into a 409 on an approval that already happened.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM opening_balances WHERE idempotency_key IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the retry key: % opening balance(s) carry one; a client retrying one of them would be refused instead of answered', carried;
    END IF;
END $$;

ALTER TABLE opening_balances
    DROP COLUMN IF EXISTS idempotency_fingerprint,
    DROP COLUMN IF EXISTS idempotency_key;
