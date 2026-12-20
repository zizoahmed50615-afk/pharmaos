-- Down for 20261212001600_alerts_global_scope.sql
--
-- branch_id goes back to NOT NULL, which means the device-wide rows have to go:
-- an alert about a login attempt has no branch to be re-filed under, and picking
-- one would be the guess this migration removed. Dropping them is the only
-- honest reverse — a re-up re-creates the condition on the next evaluation from
-- the audit ledger, which is still there.
DELETE FROM notifications WHERE branch_id IS NULL;
DELETE FROM alerts WHERE branch_id IS NULL;

ALTER TABLE notifications ALTER COLUMN branch_id SET NOT NULL;
ALTER TABLE alerts ALTER COLUMN branch_id SET NOT NULL;

DROP INDEX IF EXISTS uq_alerts_dedup_active;
CREATE UNIQUE INDEX uq_alerts_dedup_active
    ON alerts (branch_id, dedup_key) WHERE status <> 'resolved';

COMMENT ON COLUMN alerts.branch_id IS NULL;
