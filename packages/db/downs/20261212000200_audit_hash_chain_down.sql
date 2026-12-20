-- Down for 20261212000200_audit_hash_chain.sql
DROP FUNCTION IF EXISTS audit_chain_verify();
DROP TRIGGER IF EXISTS trg_audit_chain_append ON audit_logs;
DROP FUNCTION IF EXISTS audit_chain_append();
DROP INDEX IF EXISTS uq_audit_logs_chain_seq;
ALTER TABLE audit_logs
    DROP COLUMN IF EXISTS row_hash,
    DROP COLUMN IF EXISTS prev_hash,
    DROP COLUMN IF EXISTS chain_seq;
DROP FUNCTION IF EXISTS audit_row_hash(BIGINT, UUID, VARCHAR, UUID, VARCHAR, UUID, VARCHAR, UUID, INET, JSONB, TIMESTAMPTZ, TEXT);
DROP SEQUENCE IF EXISTS audit_logs_chain_seq;
