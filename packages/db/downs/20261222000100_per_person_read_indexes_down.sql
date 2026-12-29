-- Down migration for 20261222000100_per_person_read_indexes.sql
--
-- Reverting drops five indexes and nothing else. What is lost with them, stated rather than
-- discovered: every "what did this person do" read goes back to a sequential scan of the
-- table that only grows - sales by seller, credit notes by the person who took them back, a
-- cashier's drawer history, collections by a person, and a customer's purchases inside one
-- branch. Nothing becomes wrong; the reads become slower in proportion to the table, which
-- is the defect this migration removed.
--
-- No data moves: an index holds no rows of its own, so a re-up rebuilds them from the tables.

DROP INDEX IF EXISTS ix_invoices_customer_day;
DROP INDEX IF EXISTS ix_customer_ledger_entries_collector_day;
DROP INDEX IF EXISTS ix_cash_sessions_cashier_day;
DROP INDEX IF EXISTS ix_returns_seller_day;
DROP INDEX IF EXISTS ix_invoices_seller_day;
