-- Down for <number>_customer_search_arms (id assigned at landing; see the up file).
--
-- Order matters: the indexes and the generated columns go first, then the functions they are
-- built on, and the trigram index the up file dropped is restored last so a rollback leaves the
-- tree exactly as it found it.

DROP INDEX IF EXISTS idx_data_subjects_name_charfts;
DROP INDEX IF EXISTS idx_data_subjects_phone_digits_trgm;

ALTER TABLE data_subjects
    DROP COLUMN IF EXISTS name_search_grams,
    DROP COLUMN IF EXISTS phone_search_digits;

CREATE INDEX IF NOT EXISTS idx_data_subjects_name_trgm ON data_subjects
    USING GIN (normalize_arabic(full_name) gin_trgm_ops);

DROP FUNCTION IF EXISTS public.arabic_char_query(TEXT);
DROP FUNCTION IF EXISTS public.arabic_char_vector(TEXT);
DROP FUNCTION IF EXISTS public.arabic_char_phrase(TEXT);
