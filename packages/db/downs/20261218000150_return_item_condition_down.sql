-- Reverse of 20261218000150_return_item_condition.
ALTER TABLE medication_batches DROP CONSTRAINT IF EXISTS chk_batches_damaged_within_hold;
ALTER TABLE medication_batches DROP CONSTRAINT IF EXISTS chk_batches_damaged_quantity;
ALTER TABLE medication_batches DROP COLUMN IF EXISTS damaged_quantity;
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS chk_return_items_stock_disposition;
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS chk_return_items_condition;
ALTER TABLE return_items DROP COLUMN IF EXISTS stock_disposition;
ALTER TABLE return_items DROP COLUMN IF EXISTS condition;
COMMENT ON COLUMN settings.returned_stock_to_active IS NULL;
