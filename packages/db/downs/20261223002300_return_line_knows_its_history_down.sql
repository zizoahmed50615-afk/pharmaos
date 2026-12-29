-- Down for 20261223002300_return_line_knows_its_history.sql
-- The record is dropped, not un-derived: nothing else reads these columns, so removing them
-- returns the schema to the state where the already-returned quantity exists only as the sum.
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS ck_return_item_history_complete;
-- allow-destructive
ALTER TABLE return_items DROP COLUMN IF EXISTS quantity_now;
-- allow-destructive
ALTER TABLE return_items DROP COLUMN IF EXISTS quantity_previous;
