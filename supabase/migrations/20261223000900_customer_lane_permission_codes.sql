-- The two permission codes the Customers lane adds, in the database.
--
-- packages/shared/src/permissions.ts is the source of the matrix, and routers/customers.py
-- gates the new reads on `customers.history.view` and the merge on `customers.merge`. A code
-- that exists only in the matrix and the route refuses every role, which is exactly the defect
-- 20261220000500_privacy_permission_codes.sql records for the four privacy codes: a feature
-- that refuses everybody looks identical to a feature nobody may use.
--
-- A migration rather than only the boot seed, for the same reason as that one: a migration runs
-- once and is versioned, so a database at version N always has the same permission rows, and
-- drift in a permission table is silent. The generated seed (packages/db/seeds/rbac_seed.sql)
-- carries the same two codes and stays generated; this migration is the versioned floor.
--
-- customers.history.view is deliberately NOT part of customers.view. `customers.view` is every
-- role because finding a person at the counter is the job; the medicine history behind it is
-- health data (spec section 5.6), so reading it is its own grant: owner, branch manager,
-- pharmacist.
--
-- customers.merge moves money and history between two records and marks one dead, so it is a
-- manager's decision with a written reason and it is not folded into customers.edit.
--
-- Idempotent: codes are inserted only when absent, grants only when absent, and a soft-deleted
-- grant is revived rather than duplicated. Nothing is soft-deleted here.

INSERT INTO permissions (code)
SELECT v.code
FROM (VALUES
    ('customers.history.view'),
    ('customers.merge')
) AS v(code)
ON CONFLICT (code) DO UPDATE
    SET is_deleted = FALSE
    WHERE permissions.is_deleted IS DISTINCT FROM FALSE;

CREATE TEMP TABLE _customer_lane_matrix (role_code TEXT NOT NULL, permission_code TEXT NOT NULL)
    ON COMMIT DROP;
INSERT INTO _customer_lane_matrix (role_code, permission_code) VALUES
    ('super_admin', 'customers.history.view'),
    ('branch_manager', 'customers.history.view'),
    ('pharmacist', 'customers.history.view'),
    ('super_admin', 'customers.merge'),
    ('branch_manager', 'customers.merge');

INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM _customer_lane_matrix m
JOIN roles r ON r.code = m.role_code
JOIN permissions p ON p.code = m.permission_code
ON CONFLICT (role_id, permission_id) DO UPDATE
    SET is_deleted = FALSE
    WHERE role_permissions.is_deleted IS DISTINCT FROM FALSE;
