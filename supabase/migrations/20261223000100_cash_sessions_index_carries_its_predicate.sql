-- 20261223000100 — ix_cash_sessions_cashier_day carries the predicate its three siblings carry
--
-- WHY. 20261222000100 added four per-person read indexes and gave three of them
-- `WHERE NOT is_deleted`:
--
--   ix_invoices_seller_day            ON invoices (created_by, business_day) WHERE NOT is_deleted
--   ix_returns_seller_day             ON returns (created_by, business_day)  WHERE NOT is_deleted
--   ix_customer_ledger_entries_collector_day
--                                     ON customer_ledger_entries (created_by, business_day)
--                                     WHERE NOT is_deleted
--   ix_cash_sessions_cashier_day      ON cash_sessions (cashier_id, business_day)   <-- no predicate
--
-- The fourth is the odd one out, and tests/test_staff_query_plans.py asserts the rule rather than the
-- spelling: it reads the index's own definition from the catalogue and requires it to be partial on
-- live rows. So this is not a test to adjust, it is an index that lost the predicate its siblings
-- have - and the loss has a cost beyond the assertion, because a deleted drawer session stays in an
-- index the per-employee read never wants it in.
--
-- A NEW MIGRATION, NOT AN EDIT. 20261222000100 has shipped; a device that applied it has the index
-- without the predicate, and only a new migration reaches that device.
--
-- CREATE INDEX IF NOT EXISTS cannot add a predicate to an index that already exists, so the index is
-- dropped and rebuilt. It is a small index over one branch's drawer sessions; the rebuild takes the
-- same ACCESS EXCLUSIVE lock the creation did and runs inside this migration's transaction.
--
-- Measured after this migration: pg_get_indexdef on the fresh database gives
--   CREATE INDEX ix_cash_sessions_cashier_day ON public.cash_sessions USING btree (cashier_id,
--   business_day) WHERE (NOT is_deleted)
-- and tests/test_staff_query_plans.py::test_the_index_is_partial_on_live_rows passes for the
-- cash_sessions row.

DROP INDEX IF EXISTS ix_cash_sessions_cashier_day;

CREATE INDEX ix_cash_sessions_cashier_day
    ON cash_sessions (cashier_id, business_day)
    WHERE NOT is_deleted;
