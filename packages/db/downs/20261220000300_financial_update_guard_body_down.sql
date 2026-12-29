-- Reverse of 20261220000300_financial_update_guard_body: the guard goes back to its
-- 20261212001700 body.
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
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        -- The allowed columns may move. The cancelled -> completed transition is
        -- already refused by the CHECK constraint added in 20261212000400 ("is
        -- cancelled and cannot return to completed"), which fires for every role
        -- including the owner. Repeating it here would only change which message a
        -- caller sees, so this trigger does not duplicate it.
        RETURN NEW;
    END IF;

    -- Same wording as the DELETE guard (20261212001200): one family, one sentence,
    -- so a caller reading either message knows the correction is a reversing entry.
    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;
