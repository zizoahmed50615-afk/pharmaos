-- 20261218000800_branch_inventory_threshold_comments.sql
--
-- Two columns, two meanings, and nothing in the schema said which was which.
--
-- branch_inventory carried min_stock_level (DECIMAL DEFAULT 0) and reorder_point
-- (DECIMAL, nullable) since 20260711000900 with no comment on either. The stock list,
-- the shortage generator and the low-stock alert all resolve the threshold through
-- COALESCE(NULLIF(reorder_point, 0), NULLIF(min_stock_level, 0), 0) — but a screen and
-- an alert each read the columns directly for a while, and disagreed about which one
-- was the threshold. That is not a bug in the arithmetic; it is a schema that never
-- said what it meant.
--
-- The comment is the fix, and it goes on the column so the next person meets it at the
-- table rather than in a service module.

COMMENT ON COLUMN branch_inventory.reorder_point IS
    'The ordering trigger: when cached_quantity falls to or below this, reorder. Takes '
    'precedence over min_stock_level when it is set and non-zero. NULL means "not set".';

COMMENT ON COLUMN branch_inventory.min_stock_level IS
    'The floor: the stock level the branch never wants to sit below. Used as the '
    'low-stock threshold only when reorder_point is NULL or zero, so a row that sets '
    'both is governed by reorder_point.';

COMMENT ON TABLE branch_inventory IS
    'Per-branch stock for one medication. The effective low-stock threshold is the '
    'reorder point when set and non-zero, otherwise the minimum stock level, otherwise '
    'none (0 disables the check) — COALESCE(NULLIF(reorder_point, 0), '
    'NULLIF(min_stock_level, 0), 0), resolved once in '
    'inventory_service.LOW_STOCK_THRESHOLD_SQL and shared by the stock list, the '
    'shortage generator and the low-stock alert.';
