-- Manual inverse for 20270101020000 (the backfill, narrowed to where it is provable, and the coverage view).
--
-- Structure only, and the up migration says why in its own words: "there is no down that removes these
-- values, and that is deliberate. Clearing them would itself be an UPDATE the guard refuses, and it would
-- erase a recorded fact that is provable and now reported by stock_movement_cost_coverage." So this drops
-- the view and the function and leaves the costs where the backfill wrote them. The column itself goes with
-- 20270101010000's down, which runs next.
--
-- Dropping the function matters beyond tidiness: it is the only thing in the tree that disables
-- trg_stock_movements_no_update, and a function left behind after its migration is rolled back is a caller
-- that can still suspend the append-only guard on a financial table.
DROP VIEW IF EXISTS stock_movement_cost_coverage;
DROP FUNCTION IF EXISTS backfill_stock_movement_unit_cost();
