-- 20261229000900 — a cash movement carries a document number
--
-- Part 5, row 5.2, second of the three documents that had none. A drawer movement is money that
-- went into or out of a till outside a sale - a float top-up, a safe drop, a supplier payment - and
-- when the count and the report disagree the owner asks "which movement?" about a line that until
-- now had only a day, an amount and a note.
--
-- CM-YYYYMMDD-NNNN from services/numbering.py, per branch and per local day, allocated from
-- document_number_counters like every other document. The counter's kind list is closed on purpose
-- (20261217001100), so the new kind is added here, in the same shape 20261222140000 used for
-- transfers and 20261226000100 for receipts.
--
-- NULL on every movement written before this migration: those keep the identity they had rather
-- than being given a number after the fact.

ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense', 'cash_movement'));

ALTER TABLE cash_movements
    ADD COLUMN IF NOT EXISTS movement_number VARCHAR(30);

CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_movements_number
    ON cash_movements (branch_id, movement_number)
    WHERE movement_number IS NOT NULL;
