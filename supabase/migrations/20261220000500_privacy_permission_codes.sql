-- The four PDPL permission codes, in the database.
--
-- packages/shared/src/permissions.ts declared privacy.view, privacy.erase,
-- privacy.consent and privacy.retention with their roles, and routers/privacy.py
-- gates all nine privacy routes on require_permission of them - but no migration
-- ever inserted the codes, so every one of those routes answered 403 E-AUTH-002 to
-- every role, including super_admin. A feature that refuses everybody looks exactly
-- like a feature nobody may use, which is why it survived a review.
--
-- A migration rather than the boot seed, deliberately: a migration runs once and is
-- versioned, so a database at version N always has the same permission rows. A boot
-- seed runs conditionally and can drift, and drift in a permission table is silent.
-- The generated seed (packages/db/seeds/rbac_seed.sql) carries the same four codes
-- now, and it stays generated - this migration is the versioned floor the seed
-- converges to.
--
-- Idempotent: codes are inserted only when absent, grants only when absent, and a
-- soft-deleted grant is revived rather than duplicated. Nothing is soft-deleted here.

BEGIN;

INSERT INTO permissions (code)
SELECT v.code
FROM (VALUES
    ('privacy.view'),
    ('privacy.erase'),
    ('privacy.consent'),
    ('privacy.retention')
) AS v(code)
ON CONFLICT (code) DO UPDATE
    SET is_deleted = FALSE
    WHERE permissions.is_deleted IS DISTINCT FROM FALSE;

CREATE TEMP TABLE _privacy_matrix (role_code TEXT NOT NULL, permission_code TEXT NOT NULL)
    ON COMMIT DROP;
INSERT INTO _privacy_matrix (role_code, permission_code) VALUES
    ('super_admin', 'privacy.view'),
    ('branch_manager', 'privacy.view'),
    ('pharmacist', 'privacy.view'),
    ('super_admin', 'privacy.erase'),
    ('branch_manager', 'privacy.erase'),
    ('super_admin', 'privacy.consent'),
    ('branch_manager', 'privacy.consent'),
    ('pharmacist', 'privacy.consent'),
    ('cashier', 'privacy.consent'),
    ('super_admin', 'privacy.retention');

INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM _privacy_matrix m
JOIN roles r ON r.code = m.role_code
JOIN permissions p ON p.code = m.permission_code
ON CONFLICT (role_id, permission_id) DO UPDATE
    SET is_deleted = FALSE
    WHERE role_permissions.is_deleted IS DISTINCT FROM FALSE;

COMMIT;
