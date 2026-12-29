-- 20261229001000 — a supplier payment carries a document number
--
-- Part 5, row 5.2, the third document that had none. A payment to a distributor is money that left
-- the pharmacy, and the distributor's statement quotes a number for it; the ledger row carried a
-- day, an amount, a method and a note, and nothing the two sides could read to each other.
--
-- SP-YYYYMMDD-NNNN from services/numbering.py, per branch and per local day, from
-- document_number_counters. The counter's kind list is closed on purpose (20261217001100), so the
-- new kind is added here as 20261222140000 did for transfers.
--
-- ONLY PAYMENTS CARRY ONE, and that is a decision rather than an omission: supplier_ledger_entries
-- also holds payables (goods received) and collections, which are movements of the same account
-- rather than documents either side quotes. A payable's document is the purchase receipt, numbered
-- since 20261226000100. NULL therefore means "this entry is not a document", and it is NULL on
-- every row written before this migration too.

ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense', 'cash_movement', 'supplier_payment'));

ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS entry_number VARCHAR(30);

CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_ledger_entries_number
    ON supplier_ledger_entries (branch_id, entry_number)
    WHERE entry_number IS NOT NULL;
