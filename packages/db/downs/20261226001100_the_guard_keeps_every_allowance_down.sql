-- Manual inverse. Roll the application back before running this file.
--
-- The up installed the union of two bodies: the `expenses` row from 20261226000600 and the goods-in
-- allowance from 20261226000200. The down restores the body this branch had before the up - the
-- 20261226000600 text, which carries the expenses row and NOT the goods-in allowance. That is the
-- honest inverse: it puts the database back exactly where it was, defect included, because a down
-- migration that quietly keeps half of a later fix makes the rollback a different state from the one
-- anyone tested. Whoever rolls back this far has also rolled back the tests that caught the defect.
CREATE OR REPLACE FUNCTION forbid_financial_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    mutable TEXT[];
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

    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;
