-- 20261223000400 — the employment record, separate from the login account
--
-- Section 4A of the specification: "do not mix the login account with the employee's employment
-- record". The tree had exactly that mixture and no employment record at all: `users` carries a
-- username, a password hash, a role, a branch membership and an account lifecycle, and nothing
-- anywhere said when a person started, what their job is, or whether they are on leave,
-- suspended or gone. The account columns are about ACCESS. This table is about the JOB, and a
-- person can be employed with no account yet (a hire whose login is created on their first day)
-- or hold an account after their employment ended (records that must stay readable).
--
-- WHY A SEPARATE TABLE AND NOT COLUMNS ON users:
--   * the account row is written by authentication on every login (failed attempts, last_login_at,
--     token_version) and by account_status changes. Employment changes on a different rhythm and by
--     a different permission, and mixing them means an auth write and an HR write contend on one
--     row. Revocation itself is users.token_version: bumped by a role change, by a deactivation
--     (which a termination performs in the same transaction) and by a password change, and refused
--     per request by deps.get_current_user. Suspension is users.account_status, read per request by
--     the IAM authorization service. There is no access_version column: it was added by
--     20261222100000 promising a batch-concurrency guard that was never written, and dropped by
--     20261224000100 rather than left for a reader to trust;
--   * `users.is_deleted` is the account's tombstone. An employment that ended is NOT a deleted
--     account: the person's sales, drawers, returns and approvals must stay attributable.
--
-- STATUS IS NOT ACCOUNT STATUS. `users.account_status` (pending/active/suspended/deactivated) is
-- whether the system lets the account act; `employment_status` is whether the person works here.
-- They usually agree and are allowed to disagree: an employee on leave keeps a working account if
-- the pharmacy wants them to, and a terminated employee's account is switched off in the same
-- transaction (services/employment_service.py) without the employment row pretending the account
-- never existed.
--
-- PROVENANCE. An existing install has accounts that predate this table, and no true hire date is
-- recoverable from the database. The backfill therefore does NOT invent one: it records the
-- employment row with `hire_date` NULL and `record_source = 'account_backfill'`, so the employee
-- page can say "not recorded" instead of printing a date that came from the account's creation
-- and calling it a hire date. `status_effective_from` is the account's own creation date, which
-- is a fact about the account; the row says where it came from.

CREATE TABLE IF NOT EXISTS employee_employment (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- One employment record per person. The unique constraint, not the primary key, is what says
    -- that: the rest of this schema gives every table a surrogate id, and a reader who joins on
    -- user_id should find one row.
    user_id                UUID NOT NULL UNIQUE REFERENCES users(id),
    -- NULL when nobody has recorded it. A hire date is a fact about a person's life; a plausible
    -- default is a lie that a payroll conversation later inherits.
    hire_date              DATE,
    job_title              VARCHAR(100),
    employment_status      VARCHAR(20) NOT NULL DEFAULT 'active',
    -- The day the status took effect (the pharmacy's day, not the server's).
    status_effective_from  DATE,
    -- 'recorded' = a person entered it; 'account_backfill' = derived from the account at
    -- migration time. The page shows which, because "no hire date recorded" and "hired on the day
    -- the account was made" are different answers.
    record_source          VARCHAR(20) NOT NULL DEFAULT 'recorded',

    is_deleted      BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version    BIGINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by      UUID REFERENCES users(id),
    updated_by      UUID REFERENCES users(id),

    CONSTRAINT ck_employment_status CHECK (
        employment_status IN ('active', 'probation', 'on_leave', 'suspended', 'terminated')
    ),
    CONSTRAINT ck_employment_record_source CHECK (
        record_source IN ('recorded', 'account_backfill')
    ),
    -- A status without the day it started cannot answer "since when", which is the second
    -- question a manager asks and the one a dispute turns on.
    CONSTRAINT ck_employment_status_has_effective_date CHECK (
        employment_status = 'active' OR status_effective_from IS NOT NULL
        OR record_source = 'account_backfill'
    )
);

COMMENT ON TABLE employee_employment IS
    'The job record for one person: hire date, job title, employment status. Separate from the '
    'login account (users), which owns access. Status history lives in the audit ledger, not in a '
    'second table: every change is written as employee.status_changed with its reason.';
COMMENT ON COLUMN employee_employment.record_source IS
    'recorded = entered by a person; account_backfill = derived from the account when this table '
    'was introduced, with hire_date deliberately left NULL rather than invented.';

CREATE TRIGGER trg_employee_employment_touch BEFORE UPDATE ON employee_employment
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The list screen orders people by hire date and filters by status.
CREATE INDEX IF NOT EXISTS ix_employee_employment_hire
    ON employee_employment (hire_date) WHERE NOT is_deleted;
CREATE INDEX IF NOT EXISTS ix_employee_employment_status
    ON employee_employment (employment_status) WHERE NOT is_deleted;

-- One row per live account. The status is mapped from the account where the account is
-- unambiguous; `hire_date` stays NULL (see the header). A deactivated account is read as
-- 'terminated' because that is the only thing this database knows about it, and the row says the
-- reading came from the backfill rather than from a person.
INSERT INTO employee_employment (
    user_id, hire_date, job_title, employment_status, status_effective_from, record_source
)
SELECT u.id,
       NULL,
       NULL,
       CASE u.account_status
           WHEN 'suspended'   THEN 'suspended'
           WHEN 'deactivated' THEN 'terminated'
           WHEN 'pending'     THEN 'probation'
           ELSE 'active'
       END,
       u.created_at::date,
       'account_backfill'
  FROM users u
 WHERE NOT u.is_deleted
   AND NOT EXISTS (SELECT 1 FROM employee_employment e WHERE e.user_id = u.id);
