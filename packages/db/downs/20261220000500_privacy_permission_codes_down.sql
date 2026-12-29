-- Reverse of 20261220000500_privacy_permission_codes.
DELETE FROM role_permissions rp
USING permissions p
WHERE rp.permission_id = p.id AND p.code LIKE 'privacy.%';
DELETE FROM permissions WHERE code LIKE 'privacy.%';
