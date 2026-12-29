-- Reverse of 20261218000100_oversell_variance.
DROP TABLE IF EXISTS oversell_variances;
ALTER TABLE invoice_items DROP CONSTRAINT IF EXISTS chk_invoice_items_allocation;
ALTER TABLE invoice_items DROP COLUMN IF EXISTS unbatched_quantity;
-- batch_id was NOT NULL before this migration; it is restored only when no row needs the
-- null, because a row written with unbatched_quantity > 0 cannot satisfy it.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM invoice_items WHERE batch_id IS NULL) THEN
        ALTER TABLE invoice_items ALTER COLUMN batch_id SET NOT NULL;
    END IF;
END $$;
