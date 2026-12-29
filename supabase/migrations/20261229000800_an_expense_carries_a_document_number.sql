-- 20261229000800 — an expense carries a document number
--
-- Part 5, row 5.2, first of the three documents that had none. An expense is money that left the
-- pharmacy and the accountant asks "which expense?" about a paper. Until now two expenses on the
-- same day were told apart by their amount and their note, and nothing joined the owner's question
-- to the row.
--
-- The number comes from the one numbering rule (services/numbering.py): per branch, per local day,
-- PREFIX-YYYYMMDD-NNNN, allocated from document_number_counters so a deleted row cannot hand the
-- same number out twice. EXPENSE is added to that module's closed _SOURCES map, which is also what
-- the resync path reads when a counter falls behind the table.
--
-- NULL on every row written before this migration: those keep the identity they had (date, amount,
-- note) rather than being given numbers after the fact, which would put a document number on a
-- paper that was filed without one.


-- The counter's kind list is CLOSED on purpose (20261217001100): a new kind is a code change and a
-- migration, never a value somebody types. Same shape as 20261222140000 did for transfers and
-- 20261226000100 for receipts.
ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense'));

ALTER TABLE expenses
    ADD COLUMN IF NOT EXISTS expense_number VARCHAR(30);

CREATE UNIQUE INDEX IF NOT EXISTS uq_expenses_number
    ON expenses (branch_id, expense_number)
    WHERE expense_number IS NOT NULL;
