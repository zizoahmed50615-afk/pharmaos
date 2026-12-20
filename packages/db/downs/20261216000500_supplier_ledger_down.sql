-- 20261216000500_supplier_ledger_down.sql
-- Drop the supplier ledger and its index. The index goes with the table; it is not
-- named separately because a DROP TABLE removes both and naming it would imply the
-- index could outlive the table.
--
-- This deletes what the pharmacy owes its distributors if any entry was written.
-- The up created the table and nothing else writes to it in the same migration, so
-- on the from-zero run this is empty; on a live device it is a real deletion, which
-- is why it is stated here rather than discovered.
DROP TABLE IF EXISTS supplier_ledger_entries;
