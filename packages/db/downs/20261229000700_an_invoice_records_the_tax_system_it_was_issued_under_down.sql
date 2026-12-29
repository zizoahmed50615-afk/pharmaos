-- 20261229000700 — down: an invoice does not record the tax system it was issued under
--
-- Dropping the column loses no money, no stock and no filed document: what is lost is the answer to
-- "was this sale issued under the e-receipt system?", and the return path goes back to reading
-- today's branch profile - the behaviour that skipped a credit note when the profile changed
-- between a sale and its return.
--
-- So this refuses while any invoice carries a value, with the count, rather than quietly making
-- every recorded sale depend on a profile that may have moved since.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM invoices WHERE einvoice_system IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the recorded tax system: % invoice(s) say which system they were issued under, and their returns would go back to reading today''s branch profile', carried;
    END IF;
END $$;

ALTER TABLE invoices
    DROP COLUMN IF EXISTS einvoice_system;
