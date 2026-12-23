-- Down for 20261223000900_customer_lane_permission_codes.
--
-- The two codes go with their grants, not soft-deleted: this migration is the only thing that
-- created them, and a soft-deleted grant would leave a row claiming a permission the matrix no
-- longer defines. Audit rows that name an action behind these codes are untouched - audit_logs
-- is append-only and a trail does not lose entries because a permission went away.
DELETE FROM role_permissions
WHERE permission_id IN (SELECT id FROM permissions WHERE code IN
    ('customers.history.view', 'customers.merge'));
DELETE FROM permissions
WHERE code IN ('customers.history.view', 'customers.merge');
