-- Down for 20261212001200_financial_delete_guards.sql
DROP TRIGGER IF EXISTS trg_payments_no_delete ON payments;
DROP TRIGGER IF EXISTS trg_stock_movements_no_delete ON stock_movements;
DROP TRIGGER IF EXISTS trg_customer_ledger_entries_no_delete ON customer_ledger_entries;
DROP TRIGGER IF EXISTS trg_invoices_no_delete ON invoices;
DROP TRIGGER IF EXISTS trg_invoice_items_no_delete ON invoice_items;
DROP TRIGGER IF EXISTS trg_purchase_items_no_delete ON purchase_items;
DROP FUNCTION IF EXISTS forbid_financial_delete();
