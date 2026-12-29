-- 20261229000600 — down: an invoice does not keep the identity it was issued under
--
-- Dropping the column does not lose money, stock or a tax figure: the sale, its lines and its
-- payment are untouched, and the settings row still says what the branch is called now. What is
-- lost is the answer to "what did this paper say when it was handed over?", and a reprint goes
-- back to printing today's identity.
--
-- So this refuses while any invoice carries a snapshot, with the count, rather than silently
-- making every issued receipt reprint as a different document.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM invoices WHERE issuer_snapshot IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the issuer snapshot: % invoice(s) carry the identity their paper was issued under, and a reprint would print today''s settings instead', carried;
    END IF;
END $$;

ALTER TABLE invoices
    DROP COLUMN IF EXISTS issuer_snapshot;
