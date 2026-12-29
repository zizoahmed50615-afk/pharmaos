-- 20261217001000_batch_held_quantity_down.sql
-- Remove the held-quantity slice from medication_batches.
--
-- The column is the only record of which units inside a lot are held for
-- inspection. Dropping it while a hold is open would silently make those units
-- sellable, so the DROP COLUMN refuses while any hold exists - the same rule the
-- other downs in this tree follow: restore the old shape, never discard a fact the
-- old shape could not hold.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM medication_batches WHERE held_quantity > 0) THEN
        RAISE EXCEPTION
            'refusing to drop held_quantity: % batch row(s) still hold units pending '
            'inspection. Release the holds (POST /api/v1/inventory/batches/{id}/release-hold) '
            'or record the write-off first, then re-run this down.',
            (SELECT COUNT(*) FROM medication_batches WHERE held_quantity > 0);
    END IF;
END
$$;

DROP INDEX IF EXISTS idx_batches_held;

ALTER TABLE medication_batches
    DROP CONSTRAINT IF EXISTS chk_medication_batches_held;

ALTER TABLE medication_batches
    DROP COLUMN IF EXISTS held_quantity;
