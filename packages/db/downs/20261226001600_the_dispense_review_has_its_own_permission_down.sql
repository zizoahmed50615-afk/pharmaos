-- Manual inverse of 20261226001600_the_dispense_review_has_its_own_permission.sql.
--
-- The grants go before the permission, because a permission row cannot be deleted while
-- role_permissions still points at it. Both are deleted rather than soft-deleted: this down undoes a
-- migration, and a row that only exists because the migration ran has no history to preserve. The
-- one thing to know before running it is that every role loses the review queue with it - the queue
-- is then gated on nothing, which is the state the up existed to end.
DELETE FROM role_permissions
WHERE permission_id IN (SELECT id FROM permissions WHERE code = 'compliance.dispense_review');
DELETE FROM permissions WHERE code = 'compliance.dispense_review';
