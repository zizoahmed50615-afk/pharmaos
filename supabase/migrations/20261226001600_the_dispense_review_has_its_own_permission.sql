-- The dispense review queue's own permission, in the database.
--
-- packages/shared/src/permissions.ts is the source of the matrix and the compliance page gates
-- the new tab on `compliance.dispense_review`. A code that exists only in the matrix refuses
-- every role, and a feature that refuses everybody looks identical to a feature nobody may use -
-- the defect 20261220000500_privacy_permission_codes.sql records for the four privacy codes.
--
-- WHY ITS OWN CODE AND NOT compliance.tt_report. The two are different jobs: tt_report decides
-- whether this pharmacy reports to EPTTS at all, which is a configuration and licensing question,
-- while clearing a review queue is a pharmacist or supervisor acting on stock and compliance.
-- Today they coincide, and the seed below is DELIBERATELY IDENTICAL to the tt gate's roles so
-- this migration alters no one's reach; the point of a separate code is that a pharmacy can hand
-- the queue to a pharmacist without handing them the reporting configuration, and that is then a
-- role edit rather than a code change.
--
-- Idempotent: the code is inserted only when absent, grants only when absent, and a soft-deleted
-- grant is revived rather than duplicated. Nothing is soft-deleted here.

INSERT INTO permissions (code)
SELECT v.code
FROM (VALUES
    ('compliance.dispense_review')
) AS v(code)
ON CONFLICT (code) DO UPDATE
    SET is_deleted = FALSE
    WHERE permissions.is_deleted IS DISTINCT FROM FALSE;

CREATE TEMP TABLE _dispense_review_matrix (role_code TEXT NOT NULL, permission_code TEXT NOT NULL)
    ON COMMIT DROP;
-- THE THREE ROLES THAT CARRY compliance.tt_report TODAY, named by the seed rather than by a
-- query: a role added later must be granted this deliberately, not inherit a queue by existing.
INSERT INTO _dispense_review_matrix (role_code, permission_code) VALUES
    ('super_admin', 'compliance.dispense_review'),
    ('branch_manager', 'compliance.dispense_review'),
    ('pharmacist', 'compliance.dispense_review');

INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM _dispense_review_matrix m
JOIN roles r ON r.code = m.role_code
JOIN permissions p ON p.code = m.permission_code
ON CONFLICT (role_id, permission_id) DO UPDATE
    SET is_deleted = FALSE;
