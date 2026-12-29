-- 20261218000100_return_item_condition.sql
--
-- The owner's rule (app chat, 2026-12-15 18:11 EET): "المرتجع: بيرجّع الفلوس
-- والكمية بترجع للمخزون. إذا كانت بنفس حالتها (حالة سليمة)" — a return refunds the
-- money, and the quantity goes back to stock only if the item came back in the
-- same sound condition.
--
-- Until this migration return_items carried no condition at all, so the build
-- could not record the one fact the rule turns on. Every return was credited to
-- the batch and held for inspection, and one branch-wide switch
-- (settings.returned_stock_to_active) could send the whole lot, damaged or not,
-- straight back to the shelf.
--
-- The condition is a property of the returned LINE, not of the branch:
--   sound      -> the units return to sellable stock (the batch's quantity goes up
--                 and nothing holds them).
--   damaged    -> the refund still happens, but the units never become sellable:
--                 they stay inside the lot's count (the box is physically in the
--                 shop) and inside held_quantity (so sellable = quantity - held
--                 excludes them), and medication_batches.damaged_quantity is a
--                 permanent floor that release_hold cannot go below.
--   unrecorded -> nobody said. The units are held for inspection: not sellable,
--                 not written off, and a pharmacist's release can make them
--                 sellable. This is the state for a caller whose screen does not
--                 ask yet (the exchange panel), so that the gap cannot put a
--                 damaged box back on the shelf while it is open.
--
-- Historical rows keep NULL. They were returned before the condition existed,
-- and back-filling "sound" onto them would invent a fact nobody recorded.

ALTER TABLE return_items
    ADD COLUMN condition VARCHAR(10),
    ADD COLUMN stock_disposition VARCHAR(30);

ALTER TABLE return_items
    ADD CONSTRAINT chk_return_items_condition
        CHECK (condition IS NULL OR condition IN ('sound', 'damaged', 'unrecorded'));

-- The two columns cannot disagree: a line either came back sound and was
-- restocked, came back damaged and was kept out of sellable stock, or came back
-- with nobody having said which - which holds the units for inspection rather
-- than guessing. A row with one filled and the other empty is a bug, not a state.
ALTER TABLE return_items
    ADD CONSTRAINT chk_return_items_stock_disposition
        CHECK (
            (condition IS NULL AND stock_disposition IS NULL)
            OR (condition = 'sound' AND stock_disposition = 'restocked')
            OR (condition = 'damaged' AND stock_disposition = 'damaged_not_sellable')
            OR (condition = 'unrecorded' AND stock_disposition = 'held_for_inspection')
        );

COMMENT ON COLUMN return_items.condition IS
    'sound | damaged | unrecorded, stated per returned line (20261218000100). The returns screen asks sound or damaged; unrecorded is a caller that cannot ask yet, and it holds the units for inspection instead of restocking them. NULL only on returns recorded before the column existed.';
COMMENT ON COLUMN return_items.stock_disposition IS
    'restocked for a sound line, damaged_not_sellable for a damaged one, held_for_inspection for an unrecorded one; constrained to agree with condition.';

ALTER TABLE medication_batches
    ADD COLUMN damaged_quantity NUMERIC(12, 3) NOT NULL DEFAULT 0;

ALTER TABLE medication_batches
    ADD CONSTRAINT chk_batches_damaged_quantity CHECK (damaged_quantity >= 0),
    ADD CONSTRAINT chk_batches_damaged_within_hold CHECK (damaged_quantity <= held_quantity);

COMMENT ON COLUMN medication_batches.damaged_quantity IS
    'Units of this lot that came back from a customer damaged (20261218000100). Inside quantity and inside held_quantity, so never sellable; release_hold refuses to release them.';

-- The branch switch is inert from here. The line's condition decides, and a
-- branch-wide opt-in must never be able to override it. The column stays so an
-- existing settings row still loads; nothing reads it, and it is set to FALSE so
-- no pharmacy believes it is on.
COMMENT ON COLUMN settings.returned_stock_to_active IS
    'INERT since 20261218000100. Superseded by return_items.condition: a sound line returns to sellable stock, a damaged one never does. Kept for row compatibility only; no code reads it.';

UPDATE settings SET returned_stock_to_active = FALSE WHERE returned_stock_to_active;
