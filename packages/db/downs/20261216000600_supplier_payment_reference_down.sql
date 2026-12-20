-- 20261216000600_supplier_payment_reference_down.sql
-- Drop the reference column. IF EXISTS on the table as well as the column: this
-- file must be a no-op on a database where 20261216000500's down already removed
-- the table, rather than a hard error in the middle of a reverse pass.
ALTER TABLE IF EXISTS supplier_ledger_entries
    DROP COLUMN IF EXISTS reference;
