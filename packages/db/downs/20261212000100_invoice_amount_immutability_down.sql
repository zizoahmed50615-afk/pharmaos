-- Down for 20261212000100_invoice_amount_immutability.sql
DROP TRIGGER IF EXISTS trg_invoice_items_immutable ON invoice_items;
DROP TRIGGER IF EXISTS trg_invoices_amounts_immutable ON invoices;
DROP FUNCTION IF EXISTS forbid_completed_invoice_line_change();
DROP FUNCTION IF EXISTS forbid_completed_invoice_amount_change();
