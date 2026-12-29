-- Down for 20261212000500_audit_chain_dense_positions.sql
--
-- Restores the sequence-backed position from 20261212000200. The sequence is
-- recreated at the current tail so the next append continues the chain instead
-- of restarting it.
CREATE SEQUENCE IF NOT EXISTS audit_logs_chain_seq;
SELECT setval(
    'audit_logs_chain_seq',
    GREATEST((SELECT COALESCE(MAX(chain_seq), 0) FROM audit_logs), 1),
    true
);

CREATE OR REPLACE FUNCTION audit_chain_append() RETURNS trigger AS $$
DECLARE
    v_prev TEXT;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'));
    SELECT row_hash INTO v_prev FROM audit_logs ORDER BY chain_seq DESC LIMIT 1;
    NEW.chain_seq := nextval('audit_logs_chain_seq');
    NEW.prev_hash := COALESCE(v_prev, repeat('0', 64));
    NEW.row_hash := audit_row_hash(NEW.chain_seq, NEW.id, NEW.action, NEW.actor_user_id,
                                   NEW.actor_username, NEW.branch_id, NEW.entity_type,
                                   NEW.entity_id, NEW.ip_address, NEW.metadata,
                                   NEW.created_at, NEW.prev_hash);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
