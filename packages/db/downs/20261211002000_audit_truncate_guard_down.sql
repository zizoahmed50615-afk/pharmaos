-- Down for 20261211002000_audit_truncate_guard.sql
DROP TRIGGER IF EXISTS trg_audit_no_truncate ON audit_logs;
DROP FUNCTION IF EXISTS forbid_audit_truncate();
