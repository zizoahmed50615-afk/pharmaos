-- 20261229000500 — down: a credit note does not keep the name it credited
--
-- The column is a snapshot of a name that already exists in two other places: the sale line it was
-- copied from (invoice_items.sold_name) and the medication. Dropping it does not lose the sale's
-- record - that one is untouched - but it does lose the credit note's own answer to "what did this
-- note name?", and a credit note whose sale line still carries a name would go back to reading the
-- live catalogue, which is the behaviour the up migration removed.
--
-- So this refuses while any return line carries a snapshot, with the count, rather than quietly
-- making every issued credit note depend on the catalogue again.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM return_items WHERE sold_name IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the credit note name snapshot: % return line(s) carry one, and their credit notes would go back to reading the live catalogue', carried;
    END IF;
END $$;

ALTER TABLE return_items
    DROP COLUMN IF EXISTS sold_name;
