-- Manual inverse for 20270101000100 (an approved opening balance takes the family's guard).
--
-- THE JUDGEMENT, in the shape 20261230000100's down set. Dropping these triggers destroys no data;
-- what it destroys is the only thing that stopped an approved opening balance — and the reversal
-- computed from it — being rewritten or deleted. A rolled-back application is exactly the build
-- that had no guard, so a silent reversal here re-opens the hole on the day somebody is rolling
-- back because something else went wrong.
--
-- So this refuses while `opening_balances` holds any row, and says how many. The operator who
-- genuinely means it says so in the same transaction:
--
--     BEGIN;
--     SET LOCAL pharmaos.allow_guard_reversal = 'yes';
--     \i packages/db/downs/20270101000100_opening_balances_take_the_guard_down.sql
--     COMMIT;
--
-- The override is a sentence a person types, not a flag a script passes by default.

DO $$
DECLARE
    n BIGINT;
BEGIN
    IF current_setting('pharmaos.allow_guard_reversal', true) = 'yes' THEN
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'opening_balances') THEN
        EXECUTE 'SELECT count(*) FROM opening_balances' INTO n;
        IF n > 0 THEN
            RAISE EXCEPTION
                'refusing to drop the opening_balances guard: % row(s) are stored, and an approved '
                'balance with no guard can be rewritten or deleted by direct SQL. Empty the table, '
                'or SET LOCAL pharmaos.allow_guard_reversal = ''yes'' in this transaction.',
                n;
        END IF;
    END IF;
END;
$$;

DROP TRIGGER IF EXISTS trg_opening_balances_no_update ON opening_balances;
DROP TRIGGER IF EXISTS trg_opening_balances_no_delete ON opening_balances;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user')
       AND EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = 'opening_balances') THEN
        GRANT DELETE ON opening_balances TO app_user;
    END IF;
END;
$$;

DROP FUNCTION IF EXISTS forbid_opening_balance_rewrite();
