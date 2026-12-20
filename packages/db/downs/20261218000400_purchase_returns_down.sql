-- Reverse of 20261218000400_purchase_returns. The ledger's link to a purchase return is part
-- of the same migration, so it goes first: dropping the table while a foreign key still points
-- at it is the error this order exists to avoid.
ALTER TABLE supplier_ledger_entries DROP COLUMN IF EXISTS purchase_return_id;
DROP TABLE IF EXISTS purchase_return_items;
DROP TABLE IF EXISTS purchase_returns;
