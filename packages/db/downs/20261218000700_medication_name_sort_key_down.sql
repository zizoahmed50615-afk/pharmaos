-- Reverse of 20261218000700_medication_name_sort_key.
DROP INDEX IF EXISTS idx_medications_name_sort_key;
ALTER TABLE medications DROP COLUMN IF EXISTS name_sort_key;
