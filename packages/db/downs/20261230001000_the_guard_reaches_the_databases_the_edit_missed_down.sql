-- Manual inverse for 20261230001000 (the guard reaches the databases the edit missed).
--
-- THE JUDGEMENT. This migration only re-asserts a guard that should have been there; its inverse
-- would REMOVE that guard from every database, including the ones that had it before the edit. So
-- it refuses while any of the six tables holds a row, and says how many. An operator who means it
-- says so in the same transaction:
--
--     BEGIN;
--     SET LOCAL pharmaos.allow_guard_reversal = 'yes';
--     \i packages/db/downs/20261230001000_the_guard_reaches_the_databases_the_edit_missed_down.sql
--     COMMIT;

DO $$
DECLARE
    t TEXT;
    n BIGINT;
    held BIGINT := 0;
    report TEXT := '';
BEGIN
    IF current_setting('pharmaos.allow_guard_reversal', true) = 'yes' THEN
        RETURN;
    END IF;
    FOREACH t IN ARRAY ARRAY[
        'supplier_ledger_entries', 'returns', 'return_items', 'cash_sessions', 'expenses',
        'cash_movements'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('SELECT count(*) FROM %I', t) INTO n;
            IF n > 0 THEN
                held := held + n;
                report := report || format('%s=%s ', t, n);
            END IF;
        END IF;
    END LOOP;
    IF held > 0 THEN
        RAISE EXCEPTION
            'refusing to remove the append-only guard while money rows exist (%): the reversal '
            're-opens UPDATE and DELETE on the ledgers with the data still there. Re-run with '
            'SET LOCAL pharmaos.allow_guard_reversal = ''yes'' to accept that knowingly.', report;
    END IF;
END;
$$;

DROP TRIGGER IF EXISTS trg_cash_movements_no_update ON cash_movements;
DROP TRIGGER IF EXISTS trg_cash_movements_no_delete ON cash_movements;
DROP TRIGGER IF EXISTS trg_expenses_no_update ON expenses;
DROP TRIGGER IF EXISTS trg_expenses_no_delete ON expenses;
DROP TRIGGER IF EXISTS trg_cash_sessions_no_update ON cash_sessions;
DROP TRIGGER IF EXISTS trg_cash_sessions_no_delete ON cash_sessions;
DROP TRIGGER IF EXISTS trg_return_items_no_update ON return_items;
DROP TRIGGER IF EXISTS trg_return_items_no_delete ON return_items;
DROP TRIGGER IF EXISTS trg_returns_no_update ON returns;
DROP TRIGGER IF EXISTS trg_returns_no_delete ON returns;
DROP TRIGGER IF EXISTS trg_supplier_ledger_entries_no_update ON supplier_ledger_entries;
DROP TRIGGER IF EXISTS trg_supplier_ledger_entries_no_delete ON supplier_ledger_entries;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT DELETE ON supplier_ledger_entries, returns, return_items, cash_sessions, expenses,
            cash_movements TO app_user;
    END IF;
END;
$$;
