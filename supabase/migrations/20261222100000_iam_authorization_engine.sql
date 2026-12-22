-- IAM v2: a per-user DENY, an access version for batch concurrency, account status, and the
-- permission catalog's own metadata. Additive: every existing row and code keeps its meaning, and
-- the seeded matrix in packages/shared/src/permissions.ts stays the source of truth for codes.
--
-- Carried from the closed repository (20261220000100_iam_authorization_engine.sql), adapted to this
-- schema: the override table here is `user_permission_grants` (it already has reason, expiry and
-- revocation), so the DENY is a column on it rather than a second table beside it.

ALTER TABLE users ADD COLUMN IF NOT EXISTS access_version INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS account_status VARCHAR(20) NOT NULL DEFAULT 'active';
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_change_required BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS status_reason TEXT;

UPDATE users
SET account_status = CASE WHEN is_active THEN 'active' ELSE 'deactivated' END
WHERE account_status = 'active' AND NOT is_active;

ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_account_status;
ALTER TABLE users
    ADD CONSTRAINT ck_users_account_status
    CHECK (account_status IN ('pending', 'active', 'suspended', 'deactivated'));

ALTER TABLE roles ADD COLUMN IF NOT EXISTS description VARCHAR(255);

-- The catalog metadata. `code` remains the identifier; these are what a screen and an escalation
-- rule need in order to say WHY a permission matters.
ALTER TABLE permissions
    ADD COLUMN IF NOT EXISTS module VARCHAR(80),
    ADD COLUMN IF NOT EXISTS resource VARCHAR(120),
    ADD COLUMN IF NOT EXISTS action VARCHAR(40),
    ADD COLUMN IF NOT EXISTS name_ar VARCHAR(160),
    ADD COLUMN IF NOT EXISTS name_en VARCHAR(160),
    ADD COLUMN IF NOT EXISTS description TEXT,
    ADD COLUMN IF NOT EXISTS risk_level VARCHAR(10) NOT NULL DEFAULT 'low',
    ADD COLUMN IF NOT EXISTS delegable BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS requires_step_up BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS scope VARCHAR(20) NOT NULL DEFAULT 'branch',
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'active';

UPDATE permissions
SET module = INITCAP(split_part(code, '.', 1)),
    resource = split_part(code, '.', 1),
    action = split_part(code, '.', 2)
WHERE module IS NULL;

UPDATE permissions SET delegable = TRUE WHERE module IN ('sales', 'inventory', 'catalog', 'reports');
UPDATE permissions SET risk_level = 'high', requires_step_up = TRUE
WHERE code IN ('settings.users', 'settings.roles', 'settings.edit', 'settings.license');

ALTER TABLE permissions DROP CONSTRAINT IF EXISTS ck_permissions_risk;
ALTER TABLE permissions
    ADD CONSTRAINT ck_permissions_risk CHECK (risk_level IN ('low', 'medium', 'high'));

-- THE DENY. A grant row with effect='deny' subtracts a permission the role confers; 'allow' is what
-- every existing row already means, which is why the default is 'allow' and no row has to move.
ALTER TABLE user_permission_grants ADD COLUMN IF NOT EXISTS effect VARCHAR(10) NOT NULL DEFAULT 'allow';
ALTER TABLE user_permission_grants DROP CONSTRAINT IF EXISTS ck_grant_effect;
ALTER TABLE user_permission_grants
    ADD CONSTRAINT ck_grant_effect CHECK (effect IN ('allow', 'deny'));

-- One live row per (user, permission): a second allow beside a first is not two grants, it is a
-- duplicate nobody can reason about. Revoked rows keep their history and sit outside the index.
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_permission_grants_live
    ON user_permission_grants (user_id, permission_id)
    WHERE NOT is_deleted AND revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_user_permission_grants_user
    ON user_permission_grants (user_id)
    WHERE NOT is_deleted AND revoked_at IS NULL;
