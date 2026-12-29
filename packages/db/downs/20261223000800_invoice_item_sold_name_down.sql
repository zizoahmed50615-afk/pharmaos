-- 20261223000800_invoice_item_sold_name_down.sql
-- Drops the per-line sold-name snapshot. After this, a receipt and a sales row read
-- the name from medications again (the pre-snapshot behaviour), so a rename in the
-- catalogue once more rewrites the name on sales already made.

DROP INDEX IF EXISTS idx_invoice_items_sold_name;
ALTER TABLE invoice_items DROP COLUMN IF EXISTS sold_name;
