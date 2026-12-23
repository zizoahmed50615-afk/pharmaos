-- <number>_customer_search_arms.sql
--
-- ASSIGN THE NUMBER AT LANDING. The id is deliberately left as 20261223001600 so that no lane
-- can collide with another (the employees series collided with sales and customers twice on
-- 20261223000300 and 20261223000600). Rename to the next free 2026MMDDnnnn00 when this lands,
-- and rename the down file with it.
--
-- UNPROVEN, AND THE QUEUE SHOULD TREAT IT THAT WAY. The SQL below was applied to a database
-- built from all 199 migrations and measured there; the Python in this patch
-- (customer_service.list_customers and the two test files) was syntax-checked and never
-- executed, because the test harness did not get a run in the lane that wrote it. Run the suite
-- before believing it.
--
-- WHY THIS EXISTS. The customer list's search is one disjunction with three arms - a trigram
-- similarity on the normalised name, a raw ILIKE on the name, and a raw ILIKE on the phone - and
-- only the first could use an index. Measured on the shipped cluster shape (PostgreSQL 17,
-- initdb --locale-provider=builtin --builtin-locale=C.UTF-8, which is what installer/README.md
-- says the device runs) at 50,000 customer rows: the count query was a Seq Scan at 86.6ms, and
-- with enable_seqscan = off the planner walked data_subjects_pkey instead - a full table walk
-- wearing an index - at 108.8ms.
--
-- AND THE TRIGRAM ARM WAS NOT ACTUALLY THERE. pg_trgm extracts trigrams per BYTE and only for
-- characters libc calls alphanumeric. Under the builtin C.UTF-8 provider those bytes are not
-- alphanumeric, so show_trgm('بانادول') is EMPTY, 'بانادول' % 'بانادول' is FALSE, and the GIN
-- trigram index on normalize_arabic(full_name) holds nothing for Arabic rows. The index that
-- was supposed to serve the name arm could not: measured at 50,000 rows it was 80 kB (the table
-- was 4,312 kB) and every Arabic pattern through it returned all 50,000 rows for a recheck.
-- On a glibc C.UTF-8 cluster the same index is 1,960 kB and returns 5,000 - which is why the
-- guard test passed in CI and the product would not have worked at a till.
--
-- WHAT REPLACES IT. One index per kind of predicate, and none of them depends on libc ctype:
--   * the name is indexed as a PHRASE OF CHARACTERS (a GIN tsvector over arabic_char_vector()),
--     so a substring query is a phrase query. This keeps the semantics the ILIKE arm has -
--     «شرق» still finds «الشرقاوي», which a word-prefix FTS would not - and it is
--     locale-independent: to_tsvector('simple', ...) tokenises by whitespace, not by ctype.
--   * the phone is indexed as a DIGIT RUN (GIN trigram over the folded digits), because digits
--     are ASCII and trigrams work there: measured 1,472 kB, '%1234%' -> 212 rows in 0.19ms.
--   * both values are STORED generated columns, not expression indexes. Re-evaluating the fold
--     and to_tsvector() per candidate row during the GIN recheck cost 318ms on the same 50k
--     table; with the values stored the same query is 27ms. The catalogue learned this first
--     (medications.search_fold is stored for the same reason).
--
-- MEASURED AFTER, same 50,000 rows, builtin C.UTF-8, planner free to choose:
--   common name term ('محمد', 5,194 rows)   BitmapOr of both indexes, 27.3ms  (was 86.6ms)
--   selective term ('رشاد الشرقاوي', 840)   Bitmap Index Scan on the name index, 8.6ms
--   phone term ('01119999')                  Bitmap Index Scan on the phone index, 0.15ms
--   the page query (LIMIT 50)               7.7ms                            (was 83.1ms)
--
-- idx_data_subjects_name_trgm is DROPPED, not kept "just in case": it cannot serve Arabic on
-- the cluster this product ships, and its presence is what made the guard test green while the
-- search was a sequential scan. A dead index that looks alive is worse than no index.

-- ---------------------------------------------------------------------------
-- 1) The character layer. One function for the stored side and the query side,
--    so the two cannot drift about what a space is.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.arabic_char_phrase(input TEXT)
RETURNS TEXT LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  -- THE SINGLE IMPLEMENTATION OF ARABIC CHARACTER SEARCH FOR THE WHOLE PRODUCT.
  -- A second copy of this is the bug, not the alternative: two answers to one question is the
  -- defect class that has cost this tree the most. Prescription search calls these three too.
  --
  -- One token per character, so a phrase query over the result is a substring search:
  --   * arabic_search_fold() first - hamza/alef/taa-marbuta/alef-maqsura folding, Arabic-Indic
  --     digits to ASCII, tashkeel and tatweel removed, single spaces, lowercased - so a name
  --     folded here equals a name folded anywhere else in the product;
  --   * the tsquery operator characters are removed, so a name containing '&' or '(' cannot
  --     become a query the tsquery parser reads as syntax;
  --   * the space becomes TATWEEL, which fold() has just stripped from the input, so a tatweel
  --     in this output can only mean "a space was here". to_tsvector() drops a space and closes
  --     the gap, which would make "احمد علي" match "احمدعلي" - more forgiving than the ILIKE
  --     this replaces, and this layer is meant to match it, not to outgrow it.
  SELECT array_to_string(
           regexp_split_to_array(
             replace(
               regexp_replace(
                 regexp_replace(
                   public.arabic_search_fold(input),
                   '[&|!()<>:*''\\]', '', 'g'
                 ),
                 '\s+', ' ', 'g'
               ),
               ' ', U&'\0640'
             ),
             ''
           ),
           ' '
         );
$$;

COMMENT ON FUNCTION public.arabic_char_phrase(TEXT) IS
  'Arabic character search, the one implementation: arabic_search_fold(), tsquery operators '
  'removed, one token per character, each space marked with tatweel (which fold strips, so it '
  'can only mean a space). A second copy of this function is the bug.';

CREATE OR REPLACE FUNCTION public.arabic_char_vector(input TEXT)
RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT to_tsvector('simple', public.arabic_char_phrase(input));
$$;

COMMENT ON FUNCTION public.arabic_char_vector(TEXT) IS
  'to_tsvector(''simple'', arabic_char_phrase(input)): every character with its position, so a '
  'phrase query is a substring search and no collation can empty it. Backs the stored column.';

CREATE OR REPLACE FUNCTION public.arabic_char_query(input TEXT)
RETURNS tsquery LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  WITH tokens AS (
    SELECT array_remove(
             regexp_split_to_array(public.arabic_char_phrase(input), ''),
             ' '
           ) AS t
  )
  SELECT CASE WHEN cardinality(t) = 0 THEN NULL
              ELSE to_tsquery('simple', array_to_string(t, ' <-> ')) END
  FROM tokens;
$$;

COMMENT ON FUNCTION public.arabic_char_query(TEXT) IS
  'The phrase query that matches arabic_char_vector() of a stored name: same characters, same '
  'order, spaces significant. NULL for an empty search, so the arm matches nothing.';

-- ---------------------------------------------------------------------------
-- 2) The stored values. Generated, so no writer can forget them and a raw
--    INSERT cannot leave them stale.
-- ---------------------------------------------------------------------------

ALTER TABLE data_subjects
    ADD COLUMN IF NOT EXISTS name_search_grams tsvector
        GENERATED ALWAYS AS (public.arabic_char_vector(full_name)) STORED,
    ADD COLUMN IF NOT EXISTS phone_search_digits TEXT
        GENERATED ALWAYS AS (
            regexp_replace(public.arabic_search_fold(phone), '[^0-9]', '', 'g')
        ) STORED;

COMMENT ON COLUMN data_subjects.name_search_grams IS
  'The name as a phrase of characters, for substring search that works on any collation. '
  'Read-only: generated from full_name.';
COMMENT ON COLUMN data_subjects.phone_search_digits IS
  'The phone as an ASCII digit run ("0100 123 4567" -> "01001234567"), which is what the '
  'counter types and what the trigram index is built on. Read-only: generated from phone.';

-- ---------------------------------------------------------------------------
-- 3) One index per kind of predicate.
-- ---------------------------------------------------------------------------

CREATE INDEX IF NOT EXISTS idx_data_subjects_name_charfts ON data_subjects
    USING GIN (name_search_grams);

CREATE INDEX IF NOT EXISTS idx_data_subjects_phone_digits_trgm ON data_subjects
    USING GIN (phone_search_digits gin_trgm_ops);

-- The trigram index on the normalised name cannot serve Arabic on the shipped collation (see the
-- header). Keeping it would leave a second, silently dead way to search a name.
DROP INDEX IF EXISTS idx_data_subjects_name_trgm;
