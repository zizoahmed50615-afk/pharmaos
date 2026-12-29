-- Reverses 20261219000500_shortage_name_key.sql: the strengthened index and its column go,
-- and the index it replaced comes back exactly as 20261031000300 created it, predicate included.
DROP INDEX IF EXISTS uq_shortage_items_name_key;
ALTER TABLE shortage_items DROP COLUMN IF EXISTS name_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_shortage_open_name
    ON shortage_items(branch_id, kind, LOWER(name_text))
    WHERE medication_id IS NULL AND status IN ('open', 'ordered') AND NOT is_deleted;
