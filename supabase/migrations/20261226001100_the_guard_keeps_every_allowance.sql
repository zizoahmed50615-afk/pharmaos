-- 20261226001100 — one guard, two allowances, and the second one was dropped.
--
-- WHAT BROKE. 20261226000200 installed forbid_financial_update() with two ways a money row may
-- change: a purchase line may take its bonus, discount and freight in the same statement that
-- raises qty_received (a goods-in), and the ordinary bookkeeping columns may move. 20261226000600
-- replaced that body to give `expenses` its own row in the mutable CASE, and its comment said "the
-- rest of its body is the 20261212001700 text unchanged" - but 20261212001700 is not the text it
-- had to keep. 20261226000200 had already replaced 20261212001700 to add the goods-in allowance, so
-- restoring the 20261212001700 text dropped it.
--
-- WHAT THAT COST, MEASURED. The API gate's first real run inside the image (585e4308, chunk 142)
-- failed 8 tests in test_purchases_supply_terms.py and 3 in test_purchase_receipt_document.py, all
-- with "financial rows are append-only: correct purchase_items by a reversing entry, not by UPDATE"
-- on a statement that is exactly the legitimate one:
--     UPDATE purchase_items SET qty_received = ..., bonus_quantity = ...
-- A goods-in could no longer record what the delivery brought. Nothing else in the product could
-- notice: the CI suite does not run those files, so the tree was green while the write was refused.
--
-- THE FIX installs the union of the two bodies: the `expenses` row from 20261226000600 and the
-- goods-in allowance from 20261226000200, including its field-presence test, which is the reason
-- that migration exists (`NEW.qty_received` is resolved on every guarded table, and the tables
-- without the column raised instead of refusing).
--
-- WHY A NEW MIGRATION RATHER THAN AN EDIT: both predecessors are applied wherever this branch has
-- run, and a migration that changes under an applied database is the defect the immutability gate
-- exists for.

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
        -- A description is not money: it explains the row and cannot move a total. Every column
        -- that can move a total is frozen, `is_deleted` included - an expense leaves the ledger by
        -- being reversed, never by disappearing.
        WHEN 'expenses' THEN bookkeeping || ARRAY['description']
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    -- A goods-in may write what the delivery brought (20261225000100), and only a goods-in: the row
    -- must gain paid units in the same statement. Asked of the record rather than read off it, so a
    -- table without the column answers false instead of raising (20261226000200).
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
