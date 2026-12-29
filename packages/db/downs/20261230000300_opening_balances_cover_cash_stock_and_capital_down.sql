-- Down for 20261230000300: the operational sides go back out of the check.
-- Any row already recorded on cash/stock/capital has to be deleted first: the constraint
-- cannot be re-added while such a row exists, and that failure is the honest one - it says
-- which rows the downgrade would have to destroy instead of destroying them silently.
DELETE FROM opening_balances WHERE side IN ('cash', 'stock', 'capital');

ALTER TABLE opening_balances DROP CONSTRAINT IF EXISTS chk_opening_balances_side;
ALTER TABLE opening_balances
    ADD CONSTRAINT chk_opening_balances_side CHECK (side IN ('customer', 'supplier'));
