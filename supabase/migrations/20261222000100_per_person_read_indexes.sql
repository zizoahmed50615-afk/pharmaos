-- 20261222000100 — indexes for the per-person reads (who sold, who collected)
--
-- The information model already records the person on every money row: a sale
-- carries invoices.created_by, a credit note carries returns.created_by, a
-- drawer carries cash_sessions.cashier_id, a collection carries
-- customer_ledger_entries.created_by. Nothing indexes any of them, so every
-- "what did this person do" question is a sequential scan of the table that
-- only grows.
--
-- Measured shape of the reads this serves (all branch-first or person-first,
-- then a day range, because every report in this product is scoped to a
-- business_day):
--
--   sales by seller, a day or a range
--     SELECT ... FROM invoices
--      WHERE created_by = :u AND business_day >= :f AND business_day < :t
--        AND NOT is_deleted
--
--   credit notes by the person who took them back
--     SELECT ... FROM returns
--      WHERE created_by = :u AND business_day >= :f AND business_day < :t
--        AND NOT is_deleted
--
--   drawers held by a cashier (including closed ones — the only existing index
--   on cashier_id is uq_cash_sessions_open_per_cashier, partial on status =
--   'open', so a cashier's history is unindexed)
--     SELECT ... FROM cash_sessions
--      WHERE cashier_id = :u AND business_day >= :f AND business_day < :t
--
--   collections taken by a person
--     SELECT ... FROM customer_ledger_entries
--      WHERE created_by = :u AND business_day >= :f AND business_day < :t
--        AND NOT is_deleted
--
-- Ordering is (person, day) rather than (branch, person, day): a person's page
-- is a person's page across the branches they work in, and the branch filter,
-- when there is one, is a cheap recheck on rows already narrowed to one seller's
-- day. Leading with branch_id would make the owner's all-branch view of one
-- seller scan every branch.
--
-- Partial on NOT is_deleted follows the convention the other operational indexes
-- already use (idx_invoices_branch_created, idx_returns_branch): nothing is
-- hard-deleted, and a voided row is still read by id, never by this path.
--
-- A customer's purchases inside one branch get the same treatment: the existing
-- idx_invoices_customer is (customer_id) alone, so a per-customer day range
-- reads every sale that customer ever made and filters the day afterwards.

CREATE INDEX IF NOT EXISTS ix_invoices_seller_day
    ON invoices (created_by, business_day)
    WHERE NOT is_deleted;

CREATE INDEX IF NOT EXISTS ix_returns_seller_day
    ON returns (created_by, business_day)
    WHERE NOT is_deleted;

CREATE INDEX IF NOT EXISTS ix_cash_sessions_cashier_day
    ON cash_sessions (cashier_id, business_day);

CREATE INDEX IF NOT EXISTS ix_customer_ledger_entries_collector_day
    ON customer_ledger_entries (created_by, business_day)
    WHERE NOT is_deleted;

CREATE INDEX IF NOT EXISTS ix_invoices_customer_day
    ON invoices (customer_id, business_day)
    WHERE customer_id IS NOT NULL AND NOT is_deleted;
