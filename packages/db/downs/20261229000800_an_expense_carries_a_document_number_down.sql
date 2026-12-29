-- 20261229000800 — down: an expense carries no document number
--
-- Dropping the column loses no money and no ledger row: the expense, its category, its amount and
-- its drawer link are untouched. What is lost is the number the owner and the accountant quote, and
-- a printed expense no longer matches a row by anything but its date and amount.
--
-- So this refuses while any expense carries a number, with the count, rather than silently making
-- every issued expense unquotable.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM expenses WHERE expense_number IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop expense numbers: % expense(s) carry one and are quoted by it', carried;
    END IF;
END $$;

DROP INDEX IF EXISTS uq_expenses_number;

ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt'));

ALTER TABLE expenses
    DROP COLUMN IF EXISTS expense_number;
