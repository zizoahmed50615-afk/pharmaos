-- 20261214000100_ref_schema_app_user_grants.sql
--
-- Run 49319780057, step 9: the first backup on a fresh install failed.
--
--   pg_dump: error: query failed: ERROR: permission denied for schema ref
--
-- 20261212000300 granted app_user USAGE on schema public. Schema ref was created
-- afterwards, by 20261212002300, and nothing ever granted app_user anything on it.
-- The backup runs pg_dump as app_user, and pg_dump needs USAGE on every schema and
-- SELECT on every table it dumps, so on a fresh install no backup could be taken at
-- all - and a restore cannot exist without one.
--
-- SELECT only. The reference layer is replaced wholesale by a dataset release, never
-- by the application, so app_user has no business writing to it.
GRANT USAGE ON SCHEMA ref TO app_user;
GRANT SELECT ON ALL TABLES IN SCHEMA ref TO app_user;

-- Tables a later migration adds to ref are readable too, for the same reason.
ALTER DEFAULT PRIVILEGES IN SCHEMA ref
    GRANT SELECT ON TABLES TO app_user;
