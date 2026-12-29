-- down for 20261226000100_purchase_receipt_document.sql
--
-- Drops exactly what the up created, in the reverse order: the triggers, then the functions they
-- call, then the two tables. Nothing else in the tree changed shape - purchase_items gained no
-- column and forbid_financial_update was not modified - so the rollback leaves every other figure
-- where it was.
--
-- WHAT IS LOST, stated plainly: the record of what each delivery accepted and what the driver
-- refused, the receipt numbers a pharmacist may have written on a supplier's paper, and the
-- per-delivery terms. The purchase line's accumulated totals survive, because they were never
-- only here: qty_received, bonus_quantity, discount_amount and freight_amount stay on
-- purchase_items, and the batch, the movement and the payable each delivery produced stay in
-- medication_batches, stock_movements and supplier_ledger_entries. So a rollback loses the
-- document and the detail, not the stock, the debt or the quantities.
--
-- The reconstructed receipts go with the rest: they were derived from purchase_items, and the
-- figures they were derived from are still on those rows.

ALTER TABLE purchase_receipt_keys DROP COLUMN IF EXISTS purchase_receipt_id; -- allow-destructive

-- The counter list goes back to the kinds that existed before this migration.
ALTER TABLE document_number_counters DROP CONSTRAINT IF EXISTS document_number_counters_type_known;
ALTER TABLE document_number_counters ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer'));

DROP TRIGGER IF EXISTS trg_purchase_receipt_lines_no_update ON purchase_receipt_lines;
DROP TRIGGER IF EXISTS trg_purchase_receipts_no_update ON purchase_receipts;
DROP TRIGGER IF EXISTS trg_purchase_item_totals_are_receipts ON purchase_items;
DROP TRIGGER IF EXISTS trg_purchase_receipt_line_totals ON purchase_receipt_lines;

DROP FUNCTION IF EXISTS forbid_purchase_receipt_update();
DROP FUNCTION IF EXISTS purchase_item_totals_follow_its_receipts();
DROP FUNCTION IF EXISTS purchase_receipt_line_moves_its_item();
DROP FUNCTION IF EXISTS assert_purchase_item_totals_are_its_receipts(UUID);

DROP TABLE IF EXISTS purchase_receipt_lines; -- allow-destructive
DROP TABLE IF EXISTS purchase_receipts; -- allow-destructive
