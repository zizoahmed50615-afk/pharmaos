-- Down for 20261212000300_app_user_least_privilege.sql
-- The role itself is cluster-global and is NOT dropped (same reason as
-- 20260711000600_audit_log_down.sql): other databases on the device may be using
-- it. What this reverses is the privilege model and the LOGIN property.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        ALTER ROLE app_user NOLOGIN;
    END IF;
END;
$$;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    REVOKE USAGE, SELECT ON SEQUENCES FROM app_user;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM app_user;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM app_user;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM app_user;
REVOKE USAGE ON SCHEMA public FROM app_user;
