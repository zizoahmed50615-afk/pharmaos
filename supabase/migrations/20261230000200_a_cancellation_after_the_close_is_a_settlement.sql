-- 20261230000200 — a cancellation after the close is a settlement, with a number (plan ٣.٤/٣.٥)
--
-- THE DEFECT, MEASURED: cancel an invoice the morning after its drawer was counted, and the
-- day that was announced changes twice without saying so. The invoice's cash reversal came out
-- of TODAY's drawer (`cancellation_service._reverse_tenders` resolved the open session), so a
-- shift that never sold the item went short by it; and the invoice dropped out of yesterday's
-- reports, because every report reads `status = 'completed'` — so yesterday's total silently
-- became a different number from the one printed at the close.
--
-- THE DECISION THIS IMPLEMENTS (plan ٣.٤, taken, not re-opened):
--   * the cash effect returns to the DOCUMENT's day — the reversal is recorded against the
--     drawer that took the money, exactly as a post-close refund already is
--     (`cashier_service.post_close_refunds`), so the day that sold the item carries its undo;
--   * the announced total of that day does not change without a document that names the
--     difference and carries a number. That document is this row: the cancellation, numbered
--     `CXL-YYYYMMDD-NNNN`, carrying the day it settles and the amounts it moved.
--
-- WHY COLUMNS ON `invoice_cancellations` RATHER THAN A NEW TABLE. The cancellation already IS
-- the record of that act — append-only, with the reason, the performer, the approver and the
-- total frozen on it (20261223000500). A second table would be the same fact written twice and
-- two things to keep in step. What it lacked was a number, the day it settles, and the split a
-- tax report needs.
--
-- NULL MEANS NOTHING WAS ANNOUNCED. A cancellation issued while the day is still open moves no
-- announced figure, so it writes no settlement: `settlement_number` stays NULL and no report
-- lists it. Only a cancellation against a closed day settles anything.

ALTER TABLE invoice_cancellations
    ADD COLUMN IF NOT EXISTS settlement_number VARCHAR(30),
    --: The BUSINESS DAY this settlement moves — the cancelled invoice's own day, which is not
    --: the day the cancellation was performed.
    ADD COLUMN IF NOT EXISTS business_day DATE,
    --: The net-of-VAT and VAT halves of `total`, frozen here for the same reason `total` is:
    --: a tax report that re-derived them from a row somebody could still edit would not be a
    --: record.
    ADD COLUMN IF NOT EXISTS subtotal DECIMAL(12, 2),
    ADD COLUMN IF NOT EXISTS tax_amount DECIMAL(12, 2) DEFAULT 0,
    --: What the day's cost of goods moved by, so the P&L can restate the month it settles
    --: instead of quietly keeping a cost whose sale no longer exists.
    ADD COLUMN IF NOT EXISTS cost_amount DECIMAL(14, 2) DEFAULT 0;

-- One number per branch. Partial, because the rows that settle nothing carry no number and a
-- unique index over NULLs would say nothing about them anyway.
CREATE UNIQUE INDEX IF NOT EXISTS uq_invoice_cancellations_settlement_number
    ON invoice_cancellations (branch_id, settlement_number)
    WHERE settlement_number IS NOT NULL;

-- The reports read "the settlements of this day", which is the query the index serves.
CREATE INDEX IF NOT EXISTS ix_invoice_cancellations_business_day
    ON invoice_cancellations (branch_id, business_day)
    WHERE settlement_number IS NOT NULL;

COMMENT ON COLUMN invoice_cancellations.settlement_number IS
    'CXL-YYYYMMDD-NNNN from the one numbering rule. Set only when the cancellation moved a day '
    'that had already been announced (its drawer closed); NULL when nothing had been announced.';
COMMENT ON COLUMN invoice_cancellations.business_day IS
    'The business day this settlement changes: the cancelled invoice''s own day, not the day the '
    'cancellation was performed.';

-- The allocator's kind list is CLOSED on purpose (20261217001100): a new document kind is a code
-- change and a migration, never a value somebody types. 'settlement' is the new kind.
ALTER TABLE document_number_counters DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense', 'cash_movement', 'supplier_payment',
                        'settlement'));
