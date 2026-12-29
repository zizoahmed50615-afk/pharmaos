-- The catalogue's Arabic substring arm, on the same character layer the customer list
-- and the prescription search use: arabic_char_phrase / arabic_char_vector /
-- arabic_char_query from 20261223001600. This migration defines none of them. It calls
-- them, and if a third copy of that SQL ever appears in this tree it is the bug the
-- functions' own comment names.
--
-- WHY IT EXISTS, in numbers measured on the provider the installer builds
-- (PostgreSQL 17.12, initdb --locale-provider=builtin --builtin-locale=C.UTF-8,
-- datlocprovider=b, datctype=C) over the importer's 24,949 rows:
--
--   * the substring arm was a sequential scan for every Arabic query: 11.2 ms on
--     «فاموكسيل» (530 rows), 13.3 ms on «بانادول» (0 rows), 14.9 ms after the fuzzy
--     layers were repaired. Its predicate ORs search_squash LIKE '%q%' with
--     lower(trade_name) LIKE '%q%', and one unindexable arm costs the whole predicate
--     its index - the same defect the similarity layer had.
--   * the index that was supposed to serve it, idx_medications_search_squash_trgm on
--     search_squash gin_trgm_ops, holds nothing for Arabic under ctype C: show_trgm of
--     Arabic text is empty there. When it did answer, it answered on the digits - a
--     mixed query produced 4,135 index entries and 4,106 of them were removed by
--     recheck.
--   * and the fuzzy end cannot be made selective either: the ASCII search key shares
--     trigrams with 12,255 of 24,949 rows for a ten-letter Arabic query, because the
--     token code is Q+letter and every key is built from the same small alphabet. That
--     is why the similarity layer's floor is 77-190 ms whatever its predicate shape.
--     A candidate set with real selectivity is the only thing that changes it.
--
-- WHAT THIS ADDS. One stored tsvector per medication: every character of the folded,
-- space-free name as its own lexeme with its position, so a phrase query is a substring
-- search and no collation can empty it. Stored, not an expression index, for the reason
-- the customer migration measured: re-evaluating fold and to_tsvector per candidate row
-- during the GIN recheck cost 318 ms there, and the same values stored cost 27 ms.
--
-- The text fed to arabic_char_vector is arabic_search_squash of the same three columns
-- search_squash is built from, not search_squash itself: a generated column cannot
-- reference another generated column. Squashed, because the query side is the squashed
-- query and arabic_char_phrase marks a space with tatweel - so "فاموكسيل500مجم" and
-- "فاموكسيل 500 مجم" have to meet, which is what the ILIKE arm this replaces did.

ALTER TABLE medications
    ADD COLUMN IF NOT EXISTS search_chargram tsvector
        GENERATED ALWAYS AS (
            public.arabic_char_vector(
                public.arabic_search_squash(
                    coalesce(trade_name, '') || ' ' ||
                    coalesce(trade_name_ar, '') || ' ' ||
                    coalesce(scientific_name, '')
                )
            )
        ) STORED;

COMMENT ON COLUMN medications.search_chargram IS
  'The search text as a phrase of characters (arabic_char_vector of the folded, space-free '
  'name), so a substring query is a phrase query on any collation. Read-only, generated.';

-- Partial on NOT is_deleted like every other search index, because every search query
-- carries that predicate.
CREATE INDEX IF NOT EXISTS idx_medications_search_chargram
    ON medications USING GIN (search_chargram)
    WHERE NOT is_deleted;

COMMENT ON INDEX idx_medications_search_chargram IS
  'Serves the catalogue substring arm: search_chargram @@ arabic_char_query(query). Replaces '
  'the trigram path for Arabic, which cannot hold a single Arabic trigram under ctype C.';

-- NOT DONE HERE, deliberately: idx_medications_search_squash_trgm and
-- idx_medications_name_ar_squash_trgm are still in place. Neither can serve Arabic on the
-- shipped provider, but dropping an index in the same change that introduces its
-- replacement means a rollback has to restore both. They are a follow-up once this has run
-- in the field, and the down migration below does not touch them.
