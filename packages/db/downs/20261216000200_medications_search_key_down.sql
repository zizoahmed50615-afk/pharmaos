-- Down for 20261216000200_medications_search_key.
DROP INDEX IF EXISTS idx_medications_name_ar_key_trgm;
ALTER TABLE medications
    DROP COLUMN IF EXISTS name_ar_key;
