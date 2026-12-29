-- 20261229001300 — down: a stock movement does not record its day
--
-- The movement, its quantity and its batch are untouched; what is lost is the day it belongs to,
-- and a report would go back to deriving it from created_at - which moves when a zone is corrected.
-- The loss line would then read differently for a closed month.
--
-- There is no data guard here that a refusal would protect: every row can have its day recomputed
-- from created_at, which is exactly what the code did before this migration. So the down is a
-- plain reversal, and it says so rather than inventing a refusal.

DROP INDEX IF EXISTS ix_stock_movements_branch_business_day;

ALTER TABLE stock_movements
    DROP COLUMN IF EXISTS business_day;
