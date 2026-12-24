-- down for 20261225000100_purchase_line_supply_terms.sql
--
-- Drops exactly what the up created, in the reverse order: the four constraints first, then the
-- three columns. The columns carry no data any other table depends on (the batch quantity and the
-- effective price written at receipt are already in medication_batches, and the payable is already
-- one supplier_ledger_entries row), so dropping them loses the record of what was supplied but
-- cannot leave the ledger describing a different amount of money than it did before the rollback.

ALTER TABLE purchase_items DROP CONSTRAINT IF EXISTS chk_po_item_discount_cap;
ALTER TABLE purchase_items DROP CONSTRAINT IF EXISTS chk_po_item_freight_amount;
ALTER TABLE purchase_items DROP CONSTRAINT IF EXISTS chk_po_item_discount_amount;
ALTER TABLE purchase_items DROP CONSTRAINT IF EXISTS chk_po_item_bonus_quantity;

ALTER TABLE purchase_items DROP COLUMN IF EXISTS freight_amount;
ALTER TABLE purchase_items DROP COLUMN IF EXISTS discount_amount;
ALTER TABLE purchase_items DROP COLUMN IF EXISTS bonus_quantity;

-- The update guard goes back to the body 20261220000300 shipped, so a rollback leaves the
-- append-only rule exactly as it found it rather than keeping an exception for columns that no
-- longer exist.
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
        RETURN NEW;
    END IF;

    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;
