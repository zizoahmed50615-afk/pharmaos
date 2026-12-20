-- 20261212001300 — money ledgers cannot be TRUNCATE'd either (F-01 follow-up)
--
-- 20261212001200 put a BEFORE DELETE row trigger on the financial tables, which
-- is what a bug or a console session would trip. TRUNCATE walks past row
-- triggers entirely: one statement empties a ledger, no row-level rule ever
-- runs, and the owner is the one who can do it. That is exactly the silent
-- erasure the guard exists to prevent, so it needs a statement-level trigger.
--
-- TRUNCATE also takes an ACCESS EXCLUSIVE lock and is not MVCC-safe, so there is
-- no legitimate application path that wants it on a ledger: a period is not
-- "cleared", it is corrected by reversing entries, and a device is retired by
-- restoring a backup into a fresh database (a DDL path, not a data path).

CREATE OR REPLACE FUNCTION forbid_financial_truncate()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION
        'financial rows are append-only: % cannot be truncated, correct it with reversing entries',
        TG_TABLE_NAME;
END;
$$;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'payments',
        'stock_movements',
        'customer_ledger_entries',
        'invoices',
        'invoice_items',
        'purchase_items'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format(
                'DROP TRIGGER IF EXISTS trg_%s_no_truncate ON %I', t, t
            );
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_truncate BEFORE TRUNCATE ON %I '
                'FOR EACH STATEMENT EXECUTE FUNCTION forbid_financial_truncate()', t, t
            );
            -- Defense in depth, same as the DELETE revoke.
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
                EXECUTE format('REVOKE TRUNCATE ON %I FROM app_user', t);
            END IF;
        END IF;
    END LOOP;
END;
$$;
