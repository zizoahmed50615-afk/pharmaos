-- Reverse of 20261220000200_search_key_and_shortage_index_repairs: the search key goes back to
-- its 20261216000100 body and the shortage index to the one it replaced.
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
DROP INDEX IF EXISTS uq_shortage_items_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_shortage_items_name_key
    ON shortage_items (name_key) WHERE status = 'open' AND NOT is_deleted;
