-- 20261211002000_audit_truncate_guard.sql
-- The append-only audit ledger must also refuse TRUNCATE.
--
-- trg_audit_immutable (…0600) is a BEFORE UPDATE OR DELETE row trigger, and a
-- row trigger never fires for TRUNCATE: one statement emptied the whole ledger
-- with no error, which is the one way the audit trail could be erased silently
-- by the role the application itself connects as. This is a statement-level
-- trigger on TRUNCATE with the same refusal.

CREATE OR REPLACE FUNCTION forbid_audit_truncate()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only (TRUNCATE is refused)';
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_no_truncate ON audit_logs;
CREATE TRIGGER trg_audit_no_truncate
    BEFORE TRUNCATE ON audit_logs
    FOR EACH STATEMENT EXECUTE FUNCTION forbid_audit_truncate();
