-- 20261230001000 — the guard reaches the databases the edit missed
--
-- WHAT HAPPENED. 20261230000100 was edited after it was created: commit 99d1e6f added
-- `cash_movements` to its two arrays. The migration runner keys its ledger on the file STEM, so a
-- database that had already applied `20261230000100_…` never ran the edited file, and never will -
-- it sees the stem, records nothing new and skips it. The edit therefore fixed every database that
-- had not yet been migrated and silently missed every database that had, which on a real install is
-- all of them.
--
-- WHAT THIS DOES ABOUT IT. A new file with a new stem, so every database runs it once: it
-- re-creates the family's two triggers and the privilege half for the six tables, and it is written
-- to be safe on a database that already has them (CREATE OR REPLACE the function, DROP TRIGGER IF
-- EXISTS then CREATE) and on one that does not. It changes no object's meaning; it re-asserts a
-- guard that a stem-keyed runner skipped.
--
-- THE RULE THIS FILE EXISTS TO KEEP: a migration is immutable once it has been created. A fix to a
-- migration is a new migration. The edit that made this file necessary is recorded by
-- check-migration-immutability, which is what a reader should consult rather than trusting that an
-- edited file reached their database.

-- The function is replaced, not assumed: a database from before 20261230000100 may carry an older
-- body, and the six tables below need the one with the returns and cash_sessions branches.
CREATE OR REPLACE FUNCTION forbid_financial_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    mutable TEXT[];
    supplied TEXT[];
    received_more BOOLEAN := FALSE;
BEGIN
    mutable := CASE TG_TABLE_NAME
        WHEN 'invoices' THEN bookkeeping || ARRAY['customer_id', 'status', 'created_at']
        WHEN 'invoice_items' THEN bookkeeping || ARRAY['unit_cost']
        WHEN 'purchase_items' THEN bookkeeping || ARRAY['qty_received']
        WHEN 'expenses' THEN bookkeeping || ARRAY['description']
        WHEN 'returns' THEN bookkeeping || ARRAY['approved_by', 'approved_at', 'exchange_credit']
        WHEN 'cash_sessions' THEN bookkeeping || ARRAY[
            'status', 'closed_at', 'closed_by', 'expected_cash', 'counted_cash', 'discrepancy',
            'closing_notes', 'z_document', 'idempotency_key', 'idempotency_fingerprint', 'till_id'
        ]
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    IF TG_TABLE_NAME = 'purchase_items'
       AND (to_jsonb(NEW) ? 'qty_received')
       AND (to_jsonb(NEW) ->> 'qty_received')::numeric
           > (to_jsonb(OLD) ->> 'qty_received')::numeric THEN
        received_more := TRUE;
    END IF;

    IF received_more THEN
        supplied := mutable || ARRAY['bonus_quantity', 'discount_amount', 'freight_amount'];
        IF (to_jsonb(NEW) - supplied) = (to_jsonb(OLD) - supplied) THEN
            RETURN NEW;
        END IF;
    END IF;

    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;

-- The pair, for every table in the family, whether it already carried it or not.
DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'supplier_ledger_entries',
        'returns',
        'return_items',
        'cash_sessions',
        'expenses',
        'cash_movements'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('DROP TRIGGER IF EXISTS trg_%s_no_update ON %I', t, t);
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_update BEFORE UPDATE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION forbid_financial_update()', t, t
            );
            EXECUTE format('DROP TRIGGER IF EXISTS trg_%s_no_delete ON %I', t, t);
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_delete BEFORE DELETE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION forbid_financial_delete()', t, t
            );
        END IF;
    END LOOP;
END;
$$;

-- The privilege half, for the same six.
DO $$
DECLARE
    t TEXT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        RETURN;
    END IF;
    FOREACH t IN ARRAY ARRAY[
        'supplier_ledger_entries',
        'returns',
        'return_items',
        'cash_sessions',
        'expenses',
        'cash_movements'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('REVOKE DELETE ON %I FROM app_user', t);
        END IF;
    END LOOP;
    -- These two are insert-only in the application; no workflow updates a credit note's line or a
    -- supplier ledger row after it is written.
    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'return_items') THEN
        EXECUTE 'REVOKE UPDATE ON return_items FROM app_user';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'supplier_ledger_entries') THEN
        EXECUTE 'REVOKE UPDATE ON supplier_ledger_entries FROM app_user';
    END IF;
END;
$$;
