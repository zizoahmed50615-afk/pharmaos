-- Reverse of 20261219000300_return_items_batch_nullable.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM return_items WHERE batch_id IS NULL) THEN
        ALTER TABLE return_items ALTER COLUMN batch_id SET NOT NULL;
    END IF;
END $$;
