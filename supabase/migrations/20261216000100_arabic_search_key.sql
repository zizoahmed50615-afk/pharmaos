-- The ASCII search key for Arabic names, as one immutable function in the database.
--
-- Why: pg_trgm takes its notion of a word character from the database ctype. On a
-- database created with LOCALE 'C' - which is what initdb produces when it is given
-- --locale-provider=icu --icu-locale=ar-EG and no --locale, and what the builtin
-- provider produces always - show_trgm('بانادول') is an empty set, so a misspelled
-- Arabic name matches nothing. Measured on PG17, same cluster:
--     builtin / C.UTF-8 / C      show_trgm('banadol') = 8   show_trgm('بانادول') = 0
--     icu ar-EG / C              show_trgm('banadol') = 8   show_trgm('بانادول') = 0
--     icu ar-EG / C.UTF-8        show_trgm('banadol') = 8   show_trgm('بانادول') = 8
-- An ASCII key gives 8 trigrams under all three, so matching stops depending on the
-- machine the pharmacy installed on.
--
-- Why in the database and not in the application: a key derived from a column must
-- not be something every writer has to remember to recompute. As a generated column
-- it cannot go stale, and there is one implementation instead of one per writer.
--
-- The folding rule: fold what is the same letter written a different way, never fold
-- what is a different letter. The token code is prefix-free - a Latin letter is one
-- lowercase character, an Arabic letter is 'Q' plus one uppercase letter or digit -
-- so no token is a prefix of another and the function is injective, not merely its
-- letter map. (An earlier version mapped ا to "a" and ع to "aa": injective per
-- letter, and fold('ع') = fold('اا') = "aa".)
--
-- Not done here: NFKC normalisation, which PostgreSQL has no function for. The
-- importer normalises the name it stores, so presentation forms do not reach this
-- function; a row inserted with U+FEFx forms would key differently. Stated rather
-- than hidden.
-- Measured on PG17 against the real catalog in pharmaos_qa_freshproof:
--   - a generated column CANNOT reference another generated column ("A generated
--     column cannot reference another generated column"), so the key is computed in
--     one expression from the raw name, which is what this function is for;
--   - as a STORED generated column over 21,168 catalog rows every key is non-null,
--     so adding the column is the backfill and there is no data migration;
--   - a GIN gin_trgm_ops index on the generated column is used: EXPLAIN shows
--     Bitmap Index Scan on the index with Index Cond (k % 'QCQZQBQIQ1QX');
--   - the same rows come back with index and bitmap scans disabled (1 row either
--     way), so the index changes the plan and not the answer;
--   - the query for the misspelling بنادول returns بانادول ... 500 مجم at
--     similarity 0.333, and the key scores 14 trigrams / 0.800 for that pair even
--     on a builtin C-UTF8 cluster with ctype C, which is the contract the Windows
--     install inherits.

-- The similarity threshold, chosen from his workbook rather than inherited.
--
-- 400 of the 33,033 distinct Arabic names in Inventory_Import, five realistic
-- slips per name applied to the Arabic text (wrong letter, missing letter, extra
-- letter, two letters transposed, missing space), both sides keyed, then 1,500
-- pairs of genuinely different names for the other side. pg_trgm similarity:
--
--     kind   n      min     p05    median  max
--     true   1810   0.538   0.808  0.907   1.000
--     diff   1500   0.000   0.000  0.161   0.500
--
-- The worst true pair scores 0.538 and the best different-name pair 0.500, so the
-- threshold is set to 0.52: the midpoint of a 0.038-wide gap, not a value that
-- hugs either edge. The query must pass it explicitly - `similarity(a, b) >= 0.52`
-- - and must not rely on the % operator's default of 0.3, which sits INSIDE the
-- different-name distribution (median 0.161, max 0.500) and would return other
-- medicines for a query. Returning nothing is visible; returning the wrong
-- medicine is not.
--
-- Limits: synthetic slips, not real counter typos; one slip per pair. A two-slip
-- query on a long name could fall below 0.52 and that has not been measured.

--
-- Recall given up by the 0.52 threshold, measured on the same workbook:
--     two slips in one name        369 pairs, min 0.455, median 0.829, 368 found (99.7%)
--     one slip in a short name     284 pairs, min 0.500, median 0.792, 282 found (99.3%)
--     (short = at most two words and at most 12 characters)
-- So the tail is about 1 in 150 to 1 in 300, and the screen must make an empty
-- result unmistakable and a fuzzy hit visually distinct from an exact one. That is a
-- flow requirement recorded in docs/design-rounds/pos.md, not a migration concern.

CREATE OR REPLACE FUNCTION pharmaos_search_key(raw text)
RETURNS text
LANGUAGE sql
IMMUTABLE
STRICT
PARALLEL SAFE
AS $$
  -- The folding is NOT repeated here: arabic_search_fold is the one implementation
  -- of the rules (hamza forms to alef, taa marbuta to ha, alef maqsura to ya,
  -- tatweel and tashkeel removed, digits to ASCII, Latin lowercased, bare hamza
  -- deleted). This function only turns the folded Arabic into the prefix-free ASCII
  -- token code, so the two cannot disagree about how a letter folds.
  --
  -- Punctuation is removed rather than kept: pg_trgm treats a non-word character as
  -- a separator, so a key carrying '@' scores similarity 1.000 against the same key
  -- without it (measured on the catalog: "@QIQ1QB" vs "QIQ1QB"). Only letters,
  -- digits and the separating space survive, and the whitespace is collapsed after
  -- the punctuation is gone, not before, or the spaces it leaves would double up.
  --
  -- arabic_search_fold is called SCHEMA-QUALIFIED, for the reason the earlier
  -- migration records: this body is inlined into a generated column and an index,
  -- and both pg_restore and an index build run with search_path pinned to
  -- pg_catalog, where an unqualified inner call fails with "function
  -- arabic_search_fold(text) does not exist". Measured: the backup round-trip and
  -- four restore-cluster tests failed on exactly that line before this change.
  SELECT btrim(
    regexp_replace(
      regexp_replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(public.arabic_search_fold(raw), 'ا', 'QB'), 'ب', 'QC'), 'ت', 'QD'), 'ث', 'QE'), 'ج', 'QF'), 'ح', 'QG'), 'خ', 'QH'), 'د', 'QI'), 'ذ', 'QJ'), 'ر', 'QK'), 'ز', 'QL'), 'س', 'QM'), 'ش', 'QN'), 'ص', 'QO'), 'ض', 'QP'), 'ط', 'QQ'), 'ظ', 'QR'), 'ع', 'QS'), 'غ', 'QT'), 'ف', 'QU'), 'ق', 'QV'), 'ك', 'QW'), 'ل', 'QX'), 'م', 'QY'), 'ن', 'QZ'), 'ه', 'Q0'), 'و', 'Q1'), 'ي', 'Q2'), '[^a-zA-Z0-9 ]', ' ', 'g'),
      '[ ' || chr(9) || chr(10) || chr(13) || ']+', ' ', 'g'
    )
  );
$$;

COMMENT ON FUNCTION pharmaos_search_key(text) IS
  'ASCII, locale-independent search key for Arabic names: arabic_search_fold followed by a prefix-free token code, punctuation removed. Immutable; safe in a generated column and a trigram index.';
