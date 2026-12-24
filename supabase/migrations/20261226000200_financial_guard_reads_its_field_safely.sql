-- 20261226000200 — the shared financial guard must not name a field the row does not have.
--
-- WHAT BROKE, AND IT BROKE EVERY GUARDED TABLE. 20261225000100 extended
-- forbid_financial_update() so a goods-in may write a purchase line's bonus, discount and freight
-- alongside the quantity it receives. The condition it added was:
--
--     IF TG_TABLE_NAME = 'purchase_items' AND NEW.qty_received > OLD.qty_received THEN
--
-- PL/pgSQL resolves the fields of a record when it compiles the expression, not when the boolean
-- reaches them, so `NEW.qty_received` is looked up on EVERY guarded table - invoices, payments,
-- stock_movements, customer_ledger_entries - and a table without that column raises
--
--     record "new" has no field "qty_received"
--
-- instead of the guard's own sentence. So the guard still refused, with an error that says nothing
-- about why, on every money table in the product. Ten tests in the suite say so; the purchase_items
-- case the migration was written for was the one case that worked.
--
-- THE FIX is to ask the record whether it has the field before reading it, and to compare the
-- quantity as text so no cast is attempted on a column that is not there. `to_jsonb(NEW) ? 'key'`
-- is the test for presence; `->>` reads it. The condition is then safe on every table the trigger
-- is attached to, including the document-shaped ones that have no quantity at all.
--
-- WHY A NEW MIGRATION RATHER THAN AN EDIT: 20261225000100 has been applied wherever this branch has
-- run, and a migration that changes under an applied database is the defect the immutability gate
-- exists for. This replaces the function; the body it installs is the one 20261225000100 meant.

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
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    -- A goods-in may write what the delivery brought (20261225000100), and only a goods-in: the row
    -- must gain paid units in the same statement. Asked of the record rather than read off it, so a
    -- table without the column answers false instead of raising.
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
