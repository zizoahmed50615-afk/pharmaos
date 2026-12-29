-- 20261229001100 — the ledger carries the distributor's own invoice number and date
--
-- Part 5, row 5.8. A delivery arrives with two papers: the delivery note, which the pharmacy already
-- records (purchase_receipts.delivery_note_ref, 20261226000100), and the distributor's INVOICE, whose
-- number is what their end-of-month statement quotes. The payable the delivery creates carried the
-- pharmacy's own business_day and a note reading "PO PO-...", so the statement could not be matched
-- to the row that owes it - a reconciliation done by amount and date, which is how two deliveries on
-- one day get confused.
--
-- Both facts are recorded on the ledger row rather than on the receipt, because the debt is the
-- ledger row's: a receipt records what arrived, and this is what is owed for it.
--
-- NULL means the paper did not say - not that it had no number. Every row written before this
-- migration carries NULL for that reason, and so does every non-purchase entry.

ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS supplier_invoice_number VARCHAR(60),
    ADD COLUMN IF NOT EXISTS supplier_invoice_date DATE;

-- A distributor's invoice number is unique per supplier per branch: the same number twice is a
-- delivery entered twice, which is the duplicate a reconciliation finds a month later. Partial, so
-- the rows that predate this column and the entries that are not invoices are not constrained.
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_ledger_entries_invoice
    ON supplier_ledger_entries (branch_id, supplier_id, supplier_invoice_number)
    WHERE supplier_invoice_number IS NOT NULL;
