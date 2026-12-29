-- 20261229000900 — down: a cash movement carries no document number
--
-- Dropping the column loses no money: the movement, its drawer, its direction and its amount are
-- untouched, and the drawer arithmetic never read the number. What is lost is the handle the owner
-- quotes when the count and the report disagree.
--
-- So this refuses while any movement carries a number, with the count.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM cash_movements WHERE movement_number IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop movement numbers: % cash movement(s) carry one and are quoted by it', carried;
    END IF;
END $$;

DROP INDEX IF EXISTS uq_cash_movements_number;

ALTER TABLE cash_movements
    DROP COLUMN IF EXISTS movement_number;

ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense'));
