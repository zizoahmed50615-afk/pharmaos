-- 20261230000500 down — drop the index the movement reports read through.
--
-- WHAT IS LOST, AND WHY NOTHING ELSE GOES WITH IT. This migration adds one index and nothing else:
-- no column, no constraint, no data. The reports themselves filter `business_day BETWEEN :f AND :t`
-- because the service was changed in the same commit (inventory_service), and that is application
-- code, not schema - so a down cannot and must not try to put the queries back on `created_at`.
-- Rolling the service back is a revert of that commit, not of this migration.
--
-- The index goes; the stored `business_day` it indexes was added by 20261229001300 and belongs to
-- that migration's down, not this one. Dropping the column here would take a fact away from every
-- writer that fills it.
--
-- REFUSING IS NOT AN OPTION HERE, unlike a down that would delete rows: an index carries no record
-- of anything, so there is nothing to lose by dropping it and nothing to refuse over. What a down
-- must not do is drop it and leave a reader believing the reports are still indexed.

DROP INDEX IF EXISTS ix_stock_movements_branch_type_day;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_class c
         WHERE c.relname = 'ix_stock_movements_branch_type_day'
           AND c.relkind = 'i'
    ) THEN
        RAISE EXCEPTION
            'ix_stock_movements_branch_type_day still exists after the drop, so this down did not '
            'do the one thing it is for';
    END IF;
END $$;
