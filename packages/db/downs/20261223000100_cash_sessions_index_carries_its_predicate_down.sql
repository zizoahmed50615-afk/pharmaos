-- 20261223000100_cash_sessions_index_carries_its_predicate_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. The predicate on ix_cash_sessions_cashier_day, which is the whole
-- of what the up adds: after this runs the index covers deleted drawer sessions again, so the
-- per-employee read's index carries rows it never returns, and tests/test_staff_query_plans.py
-- fails its partial-index assertion for cash_sessions. No row is touched and no query answer
-- changes - the predicate is a narrowing of what the index stores, not a rule about the data - so
-- this is the one down tonight that costs a performance property rather than a fact.
--
-- It rebuilds the index exactly as 20261222000100 created it, because that is the state a device
-- that has not applied the up is in.

DROP INDEX IF EXISTS ix_cash_sessions_cashier_day;

CREATE INDEX ix_cash_sessions_cashier_day
    ON cash_sessions (cashier_id, business_day);
