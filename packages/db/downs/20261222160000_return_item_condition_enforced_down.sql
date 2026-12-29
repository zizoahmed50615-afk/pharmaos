-- Reverse of 20261222160000_return_item_condition_enforced.
DROP TRIGGER IF EXISTS trg_return_items_disposition_needs_condition ON return_items;
DROP FUNCTION IF EXISTS return_items_disposition_needs_condition();
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS chk_return_items_stock_disposition;
ALTER TABLE return_items
    ADD CONSTRAINT chk_return_items_stock_disposition
        CHECK (
            (condition IS NULL AND stock_disposition IS NULL)
            OR (condition = 'sound' AND stock_disposition = 'restocked')
            OR (condition = 'damaged' AND stock_disposition = 'damaged_not_sellable')
            OR (condition = 'unrecorded' AND stock_disposition = 'held_for_inspection')
        );
