-- 20261212000500 — a chain position that cannot come from a sequence
--
-- 20261212000200 assigned chain_seq from `nextval('audit_logs_chain_seq')` and
-- described the column as a "dense, gap-free position". It is neither. A
-- transaction that inserts an audit row and then rolls back burns the number,
-- so the next committed row lands past a hole and `audit_chain_verify()` reports
-- it as `gap: expected position N` — the exact finding a deleted row produces.
-- On a device that means one failed request which audited before failing leaves
-- the ledger permanently looking tampered, and the support report says so.
--
-- The position now comes from the ledger itself, computed under the same
-- transaction-scoped advisory lock that already serialises appends, so the only
-- way to leave a hole is to remove a committed row. The sequence is dropped:
-- two sources for one position is what produced the bug.
--
-- Existing holes are left alone. Renumbering committed rows would change the
-- hashes that make the ledger evidence, so a ledger written before this
-- migration keeps whatever holes it already had; every position written after
-- it is dense.

CREATE OR REPLACE FUNCTION audit_chain_append() RETURNS trigger AS $$
DECLARE
    v_prev TEXT;
    v_seq BIGINT;
BEGIN
    -- One writer at a time: two concurrent inserts must not chain onto the same
    -- predecessor, and MAX+1 must be read under the same lock that writes it.
    PERFORM pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'));
    SELECT COALESCE(MAX(chain_seq), 0) + 1 INTO v_seq FROM audit_logs;
    SELECT row_hash INTO v_prev FROM audit_logs ORDER BY chain_seq DESC LIMIT 1;
    NEW.chain_seq := v_seq;
    NEW.prev_hash := COALESCE(v_prev, repeat('0', 64));
    NEW.row_hash := audit_row_hash(NEW.chain_seq, NEW.id, NEW.action, NEW.actor_user_id,
                                   NEW.actor_username, NEW.branch_id, NEW.entity_type,
                                   NEW.entity_id, NEW.ip_address, NEW.metadata,
                                   NEW.created_at, NEW.prev_hash);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP SEQUENCE IF EXISTS audit_logs_chain_seq;
