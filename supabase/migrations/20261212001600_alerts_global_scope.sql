-- F-12b — a security alert is not always about a branch.
--
-- F-12 filed every alert against a branch, because inventory alerts are
-- branch-shaped. Login attempts, permission refusals and role changes are not:
-- filing them against "the first branch of a known account" was a guess, and a
-- guess in a security alert sends whoever investigates to the wrong place. The
-- honest answer is that they are device-wide, so branch_id becomes nullable and
-- NULL means exactly that.
--
-- The idempotency index has to change with it: a plain unique index treats NULLs
-- as distinct, which would let every evaluation insert another copy of the same
-- global alert. COALESCE pins NULL to one sentinel so "one live alert per
-- condition" holds for global rows too.
ALTER TABLE alerts ALTER COLUMN branch_id DROP NOT NULL;

DROP INDEX IF EXISTS uq_alerts_dedup_active;
CREATE UNIQUE INDEX uq_alerts_dedup_active
    ON alerts (COALESCE(branch_id, '00000000-0000-0000-0000-000000000000'::uuid), dedup_key)
    WHERE status <> 'resolved';

-- Delivery rows follow the same rule: a notification about a device-wide alert
-- is device-wide. Keeping NOT NULL here would force the fan-out to pick a branch
-- for a condition that has none.
ALTER TABLE notifications ALTER COLUMN branch_id DROP NOT NULL;

COMMENT ON COLUMN alerts.branch_id IS
    'The branch the condition belongs to. NULL = device-wide (security events: logins, permission refusals, role changes).';
