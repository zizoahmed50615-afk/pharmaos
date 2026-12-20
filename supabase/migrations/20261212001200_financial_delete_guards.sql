-- 20261212001200 — money rows cannot be deleted (F-01)
--
-- The financial ledgers were protected by convention only: payments and
-- stock_movements carry is_deleted and the services soft-delete, but nothing
-- stopped a DELETE — from a bug, a migration, or a console session. A deleted
-- payment does not leave a hole anyone notices: the invoice still says it was
-- paid, the drawer still expects the cash, and the day's VAT is short by exactly
-- the row that vanished.
--
-- Two layers, the same shape audit_logs already uses:
--
-- 1. A trigger that fires for EVERY role, owner included. This is the primary,
--    role-independent protection: a correction is a REVERSING ENTRY (a negative
--    payment, an opposite stock movement), never a deletion, so history keeps
--    saying what actually happened.
-- 2. A privilege revoke on the least-privilege application role, so a
--    compromised application credential cannot even attempt it.
--
-- Rows keep their is_deleted flag: the application's soft delete still works, and
-- a report can still exclude a voided row. What is gone is the ability to make a
-- money row cease to exist.

CREATE OR REPLACE FUNCTION forbid_financial_delete()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by DELETE',
        TG_TABLE_NAME;
END;
$$;

-- The ledgers a sale, a return, a purchase or a stock correction is made of.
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
                'DROP TRIGGER IF EXISTS trg_%s_no_delete ON %I', t, t
            );
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_delete BEFORE DELETE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION forbid_financial_delete()', t, t
            );
        END IF;
    END LOOP;
END;
$$;

-- Defense in depth: the application role may not even ask.
DO $$
DECLARE
    t TEXT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        CREATE ROLE app_user NOLOGIN;
    END IF;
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
            EXECUTE format('REVOKE DELETE ON %I FROM app_user', t);
        END IF;
    END LOOP;
END;
$$;
