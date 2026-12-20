-- 20261217000700_pos_draft_invoice_down.sql
-- Drop the POS draft invoice: its indexes, its trigger and the table.
--
-- Nothing else refers to it. A draft is a cart that has not become a sale, so
-- there is no invoice, no stock movement and no money that this migration could
-- orphan: the worst case is a cashier re-entering a cart that was on screen.
DROP TRIGGER IF EXISTS trg_pos_draft_invoices_touch ON pos_draft_invoices;
DROP INDEX IF EXISTS ix_pos_draft_invoice_branch;
DROP INDEX IF EXISTS ix_pos_draft_invoice_expiry;
DROP INDEX IF EXISTS uq_pos_draft_invoice_till;
DROP TABLE IF EXISTS pos_draft_invoices;
