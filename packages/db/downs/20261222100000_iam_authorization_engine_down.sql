-- Down for the IAM v2 foundation. Every column dropped here was added by
-- 20261222100000_iam_authorization_engine.sql; no pre-existing column is touched, so a rollback
-- returns the schema to the seeded matrix and nothing else.
DROP INDEX IF EXISTS ux_user_permission_grants_live;
DROP INDEX IF EXISTS ix_user_permission_grants_user;
ALTER TABLE user_permission_grants DROP CONSTRAINT IF EXISTS ck_grant_effect;
ALTER TABLE user_permission_grants DROP COLUMN IF EXISTS effect;
ALTER TABLE permissions DROP CONSTRAINT IF EXISTS ck_permissions_risk;
ALTER TABLE permissions
    DROP COLUMN IF EXISTS module,
    DROP COLUMN IF EXISTS resource,
    DROP COLUMN IF EXISTS action,
    DROP COLUMN IF EXISTS name_ar,
    DROP COLUMN IF EXISTS name_en,
    DROP COLUMN IF EXISTS description,
    DROP COLUMN IF EXISTS risk_level,
    DROP COLUMN IF EXISTS delegable,
    DROP COLUMN IF EXISTS requires_step_up,
    DROP COLUMN IF EXISTS scope,
    DROP COLUMN IF EXISTS status;
ALTER TABLE roles DROP COLUMN IF EXISTS description;
ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_account_status;
ALTER TABLE users
    DROP COLUMN IF EXISTS access_version,
    DROP COLUMN IF EXISTS account_status,
    DROP COLUMN IF EXISTS password_change_required,
    DROP COLUMN IF EXISTS last_login_at,
    DROP COLUMN IF EXISTS status_reason;
