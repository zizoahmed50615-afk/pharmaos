-- Reverse of 20261218000600_stock_movement_writeoff_cause.
ALTER TABLE stock_movements DROP CONSTRAINT IF EXISTS chk_stock_movements_writeoff_cause;
ALTER TABLE stock_movements DROP COLUMN IF EXISTS writeoff_cause;
