-- 20261214000100_ref_schema_app_user_grants_down.sql
-- Revert the ref-schema grants. app_user keeps nothing on ref, which is the state a
-- device that predates 20261214000100 is in.
--
-- The ALTER DEFAULT PRIVILEGES is reverted too: it is what makes a table added to ref
-- later readable, and leaving it behind would revert the up file only halfway. Both
-- REVOKEs are no-ops when the privilege was never granted, so this file is safe on a
-- device that never ran the up.
ALTER DEFAULT PRIVILEGES IN SCHEMA ref REVOKE SELECT ON TABLES FROM app_user;
REVOKE SELECT ON ALL TABLES IN SCHEMA ref FROM app_user;
REVOKE USAGE ON SCHEMA ref FROM app_user;
