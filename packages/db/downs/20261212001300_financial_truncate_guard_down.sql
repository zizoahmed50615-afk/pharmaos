-- Down for 20261212001300_financial_truncate_guard.sql
DROP TRIGGER IF EXISTS trg_payments_no_truncate ON payments;
DROP TRIGGER IF EXISTS trg_stock_movements_no_truncate ON stock_movements;
DROP TRIGGER IF EXISTS trg_customer_ledger_entries_no_truncate ON customer_ledger_entries;
DROP TRIGGER IF EXISTS trg_invoices_no_truncate ON invoices;
DROP TRIGGER IF EXISTS trg_invoice_items_no_truncate ON invoice_items;
DROP TRIGGER IF EXISTS trg_purchase_items_no_truncate ON purchase_items;
DROP FUNCTION IF EXISTS forbid_financial_truncate();
