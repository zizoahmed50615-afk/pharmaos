-- 20261230000300 — a closed period takes no new expense, and an unclosed month says so
--
-- Part 5, row 5.3. THE STATE THIS FIXES: the tree has no period at all. There is a DAY lock —
-- `cashier_service.document_day_is_closed` refuses a new expense into a day whose drawer was
-- counted (plan ٣.٧) — and there is nothing above it. A drawer closes every night; a month closes
-- when somebody signs a figure and reports it. Between the two there is a gap wide enough to drive
-- a month through: after the December P&L has been read and filed, an expense dated 12 December
-- is still accepted, and December's own report changes with no document saying it did.
--
-- WHAT A PERIOD IS. One branch, one calendar month, `period_start` = the 1st and `period_end` =
-- the last day, enforced below rather than assumed. A branch closes its own months: two branches
-- of one pharmacy can be at different points in their bookkeeping, and a shared period would make
-- one branch's readiness decide the other's.
--
-- THE DEFAULT, DECIDED HERE RATHER THAN LEFT TO THE IMPLEMENTER. A period nobody has closed is
-- OPEN, and there is no automatic close. An auto-close would refuse the owner's own backlog on the
-- first day it ran, and it would declare a month "reported" that nobody has ever read — the same
-- defect as announcing a total no count produced. But an open-by-default lock is decoration if
-- nothing ever closes it, so the absence is made VISIBLE instead of silent: `unclosed_past_periods`
-- (the service beside this migration) names every ended month that holds money rows and was never
-- closed, and the period screen shows them as UNCLOSED. On the day a pharmacy first opens the
-- screen it sees every month it has traded and never signed, which is the true state, not a
-- comfortable one.
--
-- THE MATRIX, per document type, because "refused" and "correcting entry" are both defensible and
-- a choice left unwritten is made differently in each service:
--
--   expense dated inside a closed period          REFUSED. That is 5.3's exit criterion, and the
--                                                 trigger below is what enforces it for a write
--                                                 path that never calls the service.
--   reversal of an expense in a closed period     ALLOWED, and it is the only way such a row moves.
--                                                 `reverses_expense_id` is the marker: a reversal is
--                                                 the correcting entry, it carries the original's own
--                                                 date, and the pair nets to zero in the same month.
--   the corrected expense that replaces it        ALLOWED, and it lands in the OPEN period. The
--                                                 asymmetry is deliberate (plan ٣.٧): the reversal
--                                                 belongs to the month it corrects, the replacement
--                                                 belongs to the month it is posted in.
--   return or credit note against a sale whose
--   invoice sits in a closed period               ALLOWED as a SETTLEMENT, not as an edit: it lands
--                                                 in the open period and names the closed document
--                                                 (plan ٣.٤/٣.٥, the CXL- number). Enforced by
--                                                 `cancellation_service`, not by this trigger — the
--                                                 closed month's announced total changes only through
--                                                 a row that says what changed.
--   purchase return, supplier payment, drawer
--   movement                                      NOT CHECKED HERE, and said so rather than assumed:
--                                                 each is dated in the open period by construction in
--                                                 its own service, and the ledger (part ١١, M5)
--                                                 extends this same table to every document. This
--                                                 migration locks the one table 5.3 names.

CREATE TABLE IF NOT EXISTS accounting_periods (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    period_start        DATE NOT NULL,
    period_end          DATE NOT NULL,
    status              VARCHAR(16) NOT NULL DEFAULT 'open',
    closed_at           TIMESTAMPTZ,
    closed_by           UUID REFERENCES users(id),
    reopened_at         TIMESTAMPTZ,
    reopened_by         UUID REFERENCES users(id),
    reopen_reason       VARCHAR(500),
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),
    CONSTRAINT chk_accounting_period_status CHECK (status IN ('open', 'closed')),
    -- A period is a calendar month or it is not a period. Half a month would let a report be
    -- filed for a span nobody can close.
    CONSTRAINT chk_accounting_period_is_a_month CHECK (
        EXTRACT(DAY FROM period_start) = 1
        AND period_end = (period_start + INTERVAL '1 month - 1 day')::date
    ),
    -- Closed means somebody signed it: a status with no name and no time behind it is a flag,
    -- and a flag is what this table exists to replace.
    CONSTRAINT chk_accounting_period_closed_shape CHECK (
        status = 'open' OR (closed_at IS NOT NULL AND closed_by IS NOT NULL)
    ),
    CONSTRAINT uq_accounting_period_span UNIQUE (branch_id, period_start)
);

CREATE INDEX IF NOT EXISTS ix_accounting_periods_branch_status
    ON accounting_periods (branch_id, status, period_start DESC);

-- A PERIOD IS A RECORD, NOT A SETTING. It is never deleted, never moved, and never re-pointed at
-- another branch; it may be reopened, and a reopen must say why, because the alternative is a
-- month that was reported becoming writable with nobody's name on the decision.
CREATE OR REPLACE FUNCTION forbid_accounting_period_rewrite()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION
            'accounting periods are records: the period starting % cannot be deleted',
            OLD.period_start;
    END IF;

    IF NEW.branch_id <> OLD.branch_id
       OR NEW.period_start <> OLD.period_start
       OR NEW.period_end <> OLD.period_end THEN
        RAISE EXCEPTION
            'a period is its span: it cannot be moved, resized or handed to another branch';
    END IF;

    IF OLD.status = 'closed' AND NEW.status = 'open'
       AND COALESCE(BTRIM(NEW.reopen_reason), '') = '' THEN
        RAISE EXCEPTION
            'reopening the period starting % needs a reason: nothing else says why a month that '
            'was reported became writable again', OLD.period_start;
    END IF;

    IF OLD.status = 'closed' AND NEW.status = 'closed'
       AND (NEW.closed_at IS DISTINCT FROM OLD.closed_at
            OR NEW.closed_by IS DISTINCT FROM OLD.closed_by) THEN
        RAISE EXCEPTION
            'the close of % is a fact: re-close it only after reopening it with a reason',
            OLD.period_start;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_accounting_periods_no_delete ON accounting_periods;
CREATE TRIGGER trg_accounting_periods_no_delete
    BEFORE DELETE ON accounting_periods
    FOR EACH ROW EXECUTE FUNCTION forbid_accounting_period_rewrite();

DROP TRIGGER IF EXISTS trg_accounting_periods_no_rewrite ON accounting_periods;
CREATE TRIGGER trg_accounting_periods_no_rewrite
    BEFORE UPDATE ON accounting_periods
    FOR EACH ROW EXECUTE FUNCTION forbid_accounting_period_rewrite();

-- THE LOCK ITSELF, in the database rather than only in the service, for the same reason every
-- other money rule in this family is doubled: a write path that never loads the service still
-- cannot date a row into a month somebody signed.
CREATE OR REPLACE FUNCTION expenses_respect_the_closed_period()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    closed_start DATE;
    closed_end   DATE;
BEGIN
    -- The correcting entry, and only it: a reversal carries the original's date on purpose.
    IF NEW.reverses_expense_id IS NOT NULL THEN
        RETURN NEW;
    END IF;

    SELECT period_start, period_end INTO closed_start, closed_end
      FROM accounting_periods
     WHERE branch_id = NEW.branch_id
       AND status = 'closed'
       AND NEW.expense_date BETWEEN period_start AND period_end
     LIMIT 1;

    IF closed_start IS NOT NULL THEN
        RAISE EXCEPTION
            'the period % to % is closed: a new expense cannot be dated into it. Date it in the '
            'open period, or reverse the row that is already there',
            closed_start, closed_end;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_expenses_respect_the_closed_period ON expenses;
CREATE TRIGGER trg_expenses_respect_the_closed_period
    BEFORE INSERT ON expenses
    FOR EACH ROW EXECUTE FUNCTION expenses_respect_the_closed_period();

-- The privilege half, as everywhere in this family: the application role does not need DELETE on
-- a period, and a credential that leaks cannot erase the record of a month having been signed.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        EXECUTE 'REVOKE DELETE ON accounting_periods FROM app_user';
        EXECUTE 'GRANT SELECT, INSERT, UPDATE ON accounting_periods TO app_user';
    END IF;
END;
$$;
