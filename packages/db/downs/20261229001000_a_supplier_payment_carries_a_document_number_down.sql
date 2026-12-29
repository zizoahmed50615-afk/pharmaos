-- 20261229001000 — down: a supplier payment carries no document number
--
-- The ledger row, its amount, its method and its supplier are untouched by dropping the column; the
-- balance a pharmacy reads is the sum of those rows and never read the number. What is lost is the
-- handle the distributor's statement and the pharmacy's own books quote to each other.
--
-- So this refuses while any payment carries a number, with the count.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM supplier_ledger_entries WHERE entry_number IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop supplier payment numbers: % ledger entr(ies) carry one and are quoted by it', carried;
    END IF;
END $$;

DROP INDEX IF EXISTS uq_supplier_ledger_entries_number;

ALTER TABLE supplier_ledger_entries
    DROP COLUMN IF EXISTS entry_number;

ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense', 'cash_movement'));
