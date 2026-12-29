-- Manual inverse for 20261230000100 (five money tables take the guard).
--
-- THE JUDGEMENT, because a down that removes an append-only guard is not a formality.
--
-- Dropping these triggers destroys no data. What it does destroy is the only thing that
-- stopped a money row being edited or deleted - and it destroys it on a database that, on
-- any real install, is full of money rows. A rolled-back application is exactly the build
-- that had no guard, so a silent reversal here re-opens the hole on the worst possible day:
-- the day somebody is rolling back because something else went wrong.
--
-- So this refuses while any of the five tables holds a row, and says how many. The operator
-- who genuinely means it - an empty development database, or a rollback accepted with the
-- data in hand - says so in the same transaction:
--
--     BEGIN;
--     SET LOCAL pharmaos.allow_guard_reversal = 'yes';
--     \i packages/db/downs/20261230000100_five_money_tables_take_the_guard_down.sql
--     COMMIT;
--
-- The override is a sentence a person types, not a flag a script passes by default.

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
            'refusing to remove the append-only guard while money rows exist (%): the '
            'reversal would re-open UPDATE and DELETE on the ledgers with the data still '
            'there. Re-run with SET LOCAL pharmaos.allow_guard_reversal = ''yes'' to accept '
            'that knowingly.', report;
    END IF;
END;
$$;

-- The triggers this migration (re)created. `expenses` keeps its pair from 20261226000600,
-- which this down leaves in place: that migration is still applied, so its guard stays.
DROP TRIGGER IF EXISTS trg_supplier_ledger_entries_no_update ON supplier_ledger_entries;
DROP TRIGGER IF EXISTS trg_supplier_ledger_entries_no_delete ON supplier_ledger_entries;
DROP TRIGGER IF EXISTS trg_returns_no_update ON returns;
DROP TRIGGER IF EXISTS trg_returns_no_delete ON returns;
DROP TRIGGER IF EXISTS trg_return_items_no_update ON return_items;
DROP TRIGGER IF EXISTS trg_return_items_no_delete ON return_items;
DROP TRIGGER IF EXISTS trg_cash_sessions_no_update ON cash_sessions;
DROP TRIGGER IF EXISTS trg_cash_sessions_no_delete ON cash_sessions;
DROP TRIGGER IF EXISTS trg_cash_movements_no_update ON cash_movements;
DROP TRIGGER IF EXISTS trg_cash_movements_no_delete ON cash_movements;

-- The privileges go back to what 20261212000300 granted, so the rolled-back tree is the tree
-- that migration described: DELETE everywhere, minus the six ledgers it revoked.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        RETURN;
    END IF;
    GRANT DELETE ON supplier_ledger_entries, returns, return_items, cash_sessions, expenses,
        cash_movements TO app_user;
    GRANT UPDATE ON return_items, supplier_ledger_entries TO app_user;
END;
$$;

-- And the guard function goes back to its 20261226001100 body: the goods-in allowance and the
-- `expenses` branch, without the `returns` and `cash_sessions` rows this migration added.
-- Restoring it is what makes the re-up idempotent rather than additive.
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
