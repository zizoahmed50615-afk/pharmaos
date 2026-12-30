-- 20261230000500 — the movement reports read the day the movement belongs to
--
-- Part 5, row 5.12's other half, finished. `20261229001300` gave stock_movements a `business_day`
-- for exactly this reason: a day derived from `created_at` at read time resolves against whatever
-- timezone the connection carries, so correcting a pharmacy's zone - or a session opened under a
-- different setting - re-files last month's write-offs and changes a closed month's profit.
-- `reporting_service`'s stock-loss line was moved to the stored day then. The two movement reports
-- were not: `movement_report` and `expiry_waste_report` still compared `created_at` against a
-- timestamp window, and their own docstring still pointed at
-- `idx_movements_branch_type_created` (branch_id, movement_type, created_at).
--
-- So the queries now filter `business_day BETWEEN :f AND :t`, and this index is what serves them.
-- Neither existing index can: `idx_movements_branch_type_created` has no business_day, and
-- `ix_stock_movements_branch_business_day` has no movement_type. A report that asks "this type, in
-- these days" needs both, in that order, because the type is the selective column and the day range
-- is what the index then walks.
--
-- Partial on `NOT is_deleted`, like both indexes it joins: every read filters deleted rows out, and
-- a deleted movement is not history a report should have to skip over row by row.
--
-- THE OLD INDEX STAYS. It still serves any read that genuinely ranges over `created_at` (an audit
-- trail, an export ordered by when a row was written), and dropping it would be a different
-- decision than the one this migration makes.

CREATE INDEX IF NOT EXISTS ix_stock_movements_branch_type_day
    ON stock_movements (branch_id, movement_type, business_day)
    WHERE NOT is_deleted;

COMMENT ON INDEX ix_stock_movements_branch_type_day IS
    'The movement reports'' access pattern (20261230000500): one branch, one movement type, a range of the days the movements belong to. business_day is stored, never derived from created_at at read time.';
