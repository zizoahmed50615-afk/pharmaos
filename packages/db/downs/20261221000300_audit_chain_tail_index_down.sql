-- Down for 20261221000300_audit_chain_tail_index.sql.
-- Dropping the index costs performance, never correctness: the tail read falls back to the
-- scan and sort it used before, and the chain's ordering is unchanged either way.
DROP INDEX IF EXISTS public.idx_audit_logs_chain_tail;
