-- Down for 20261223001700_catalog_search_chargram.
-- Only what this migration created. The arabic_char_* functions belong to
-- 20261223001600 and the trigram indexes this migration deliberately left in place
-- are not touched here either.
DROP INDEX IF EXISTS idx_medications_search_chargram;
ALTER TABLE medications
    DROP COLUMN IF EXISTS search_chargram;
