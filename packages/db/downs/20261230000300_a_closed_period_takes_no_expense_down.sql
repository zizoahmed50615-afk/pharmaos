-- Manual inverse for 20261230000300 (a closed period takes no expense).
--
-- THE JUDGEMENT, because this one is not symmetrical with the other downs in this directory.
-- Dropping the table destroys the record of which months were signed, who signed them and when -
-- and unlike a guard trigger, that data cannot be rebuilt from the documents: the documents never
-- knew a month was closed. Dropping the trigger alone re-opens the hole 5.3 exists to close.
--
-- So this refuses while ANY period row exists at all, closed or open, and says how many of each.
-- An operator who genuinely means it says so in the same transaction:
--
--     BEGIN;
--     SET LOCAL pharmaos.allow_guard_reversal = 'yes';
--     \i packages/db/downs/20261230000300_a_closed_period_takes_no_expense_down.sql
--     COMMIT;

DO $$
DECLARE
    n_all    BIGINT := 0;
    n_closed BIGINT := 0;
BEGIN
    IF current_setting('pharmaos.allow_guard_reversal', true) = 'yes' THEN
        RETURN;
    END IF;

    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'accounting_periods') THEN
        EXECUTE 'SELECT count(*) FROM accounting_periods' INTO n_all;
        EXECUTE 'SELECT count(*) FROM accounting_periods WHERE status = ''closed''' INTO n_closed;
    END IF;

    IF n_all > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the period record: % period row(s) exist, % of them closed. The '
            'months a pharmacy signed cannot be rebuilt from its documents, because the documents '
            'never knew. Re-run with SET LOCAL pharmaos.allow_guard_reversal = ''yes'' to accept '
            'that knowingly.', n_all, n_closed;
    END IF;
END;
$$;

DROP TRIGGER IF EXISTS trg_expenses_respect_the_closed_period ON expenses;
DROP TRIGGER IF EXISTS trg_accounting_periods_no_rewrite ON accounting_periods;
DROP TRIGGER IF EXISTS trg_accounting_periods_no_delete ON accounting_periods;

DROP FUNCTION IF EXISTS expenses_respect_the_closed_period();
DROP FUNCTION IF EXISTS forbid_accounting_period_rewrite();

DROP TABLE IF EXISTS accounting_periods;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        EXECUTE 'GRANT DELETE ON accounting_periods TO app_user';
    END IF;
END;
$$;
