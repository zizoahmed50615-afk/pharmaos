-- 20261212000300_app_user_least_privilege.sql
-- G-03 (master plan v2, item A1): make `app_user` a role the application can
-- actually run as, and make the documented REVOKEs bite.
--
-- Today the API connects as the database OWNER (`pharmaos`), and `app_user` is
-- NOLOGIN with no grants: the REVOKE statements on audit_logs, license_state,
-- controlled_substance_log and license_clock_events protect nothing, because
-- nobody ever connects as that role. An owner also ignores every one of those
-- REVOKEs and can disable any trigger — which is exactly the hole the audit hash
-- chain is there to make visible.
--
-- What this migration does:
--   * app_user becomes a real login role: LOGIN, NOINHERIT, and explicitly not
--     SUPERUSER / CREATEDB / CREATEROLE / BYPASSRLS. The password is NOT set
--     here — the installer and `pharmaos-api db-app-password` set it from the
--     keystore, so no credential ever lives in a migration file.
--   * it gets the ordinary DML it needs on every current table and sequence, plus
--     default privileges so future tables inherit the same shape;
--   * the sensitive tables keep their revokes (restated here so the end state is
--     visible in one place);
--   * it is granted no ownership anywhere, so ALTER TABLE (and therefore
--     `DISABLE TRIGGER`) is impossible for it, not merely discouraged.
--
-- The API switching its DSN to app_user is the runtime half: config.db_user
-- already exists, and the installer supplies the password from the keystore.
-- This migration is what makes that switch possible and safe.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        CREATE ROLE app_user NOLOGIN;
    END IF;
    ALTER ROLE app_user LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
END;
$$;

GRANT USAGE ON SCHEMA public TO app_user;

-- Ordinary application DML on everything that exists today…
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_user;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_user;

-- …and on everything a later migration adds.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO app_user;

-- Functions the application calls, and the trigger functions it fires as
-- SECURITY INVOKER (audit chain, subtotal invariant, amount immutability).
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO app_user;

-- Restated revokes: the end state, in one place, so a future GRANT ALL cannot
-- quietly re-open them.
REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM app_user;
REVOKE UPDATE, DELETE ON controlled_substance_log FROM app_user;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON license_clock_events FROM app_user;
REVOKE UPDATE, DELETE, TRUNCATE ON license_state FROM app_user;

-- Sanity: app_user must not own anything. If a future migration creates a table
-- while connected as app_user, that table's triggers would be its to disable.
DO $$
DECLARE
    owned INT;
BEGIN
    SELECT count(*) INTO owned
      FROM pg_class c
      JOIN pg_roles r ON r.oid = c.relowner
     WHERE r.rolname = 'app_user'
       AND c.relnamespace = 'public'::regnamespace;
    IF owned > 0 THEN
        RAISE EXCEPTION 'app_user owns % object(s) in public — it must own none', owned;
    END IF;
END;
$$;
