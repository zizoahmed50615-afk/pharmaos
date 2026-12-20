-- 20261221000300_audit_chain_tail_index.sql
-- The chain's tail read is O(n) on the one table that only grows, and it is on the hot
-- path of every write in the product.
--
-- audit_chain_append() reads the tail with
--     SELECT row_hash FROM audit_logs ORDER BY chain_seq DESC NULLS LAST LIMIT 1
-- and uq_audit_logs_chain_seq is a plain btree (chain_seq) - ASC NULLS LAST. A backwards
-- scan of it yields DESC NULLS FIRST, which is NOT the ordering the statement asks for,
-- so the planner cannot use it and falls back to a scan plus a sort.
--
-- MEASURED on 500,000 rows (a pharmacy after roughly a year), PostgreSQL 17:
--   before: Limit -> Gather Merge -> Sort (top-N heapsort) -> Parallel Seq Scan
--           161.4 ms, 14,780 shared buffers
--   after:  Limit -> Index Scan using idx_audit_logs_chain_tail
--           0.050 ms, 4 shared buffers
--   and on the real path, one INSERT that fires the trigger:
--           124.4 ms -> 4.6 ms (three runs each, stable)
--
-- The index is an exact match for the statement's ordering, including NULLS LAST, so the
-- plan changes and the meaning of "the tail" does not. Rows whose position is not assigned
-- yet (the deferred trigger has not run) are NULL and sort last, exactly as before; the
-- scan starts at the highest committed position and stops after one row.
--
-- CREATE INDEX rather than CONCURRENTLY, deliberately: this repository applies every
-- migration inside one transaction (apply-migrations.sh and migrations_runner.py), where
-- CONCURRENTLY cannot run. The measured build is 0.26 s on 500k rows, taken during the
-- upgrade window when the API is stopped.

CREATE INDEX IF NOT EXISTS idx_audit_logs_chain_tail
    ON public.audit_logs (chain_seq DESC NULLS LAST);

COMMENT ON INDEX public.idx_audit_logs_chain_tail IS
    'Serves the chain append''s tail read (ORDER BY chain_seq DESC NULLS LAST LIMIT 1). '
    'The unique index cannot: it is ASC NULLS LAST, and a backwards scan of it returns '
    'NULLS FIRST. Exact-ordering match on purpose - the chain''s meaning must not change.';
