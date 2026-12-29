-- TWO FIXES THAT REACHED FRESH INSTALLS AND NOT THE DATABASES THAT ALREADY RAN THE FILE.
--
-- Both files were edited in place after release, and the runner keys its ledger on the file stem, so a
-- database that applied the stem before the edit never re-ran it. Triage of the five edits to
-- 20261216000100_arabic_search_key.sql and the three to 20261219000500_shortage_name_key.sql, by what each
-- edit changed rather than by which file it is in:
--
--   arabic_search_key  44aa1e17  BEHAVIOUR - the key function calls public.arabic_search_fold qualified.
--                                Unqualified, the call resolves against whatever search_path is in force,
--                                which is the restore that could not run (gate-api.sh's header records it).
--                      5f0fa97b  formatting only - the same expression wrapped across lines.
--                      3c0cb41a, 1b59af35, 8b1e2369  comments and documentation only.
--   shortage_name_key  be2ffcc1  BEHAVIOUR - the collision check calls pharmaos_search_key, not the
--                                arabic_search_key that does not exist.
--                      6fcc6dee  BEHAVIOUR - uq_shortage_open_name is dropped and the live-status partial
--                                index replaces it. Widened instead, two indexes refuse the same act with
--                                two different reasons.
--                      03049d15  message text only - "live" added to a RAISE NOTICE.
--
-- So this file ships the two behaviours again, idempotently: CREATE OR REPLACE on the function, and a DROP
-- before the CREATE for the index, because the index shipped with IF NOT EXISTS and an existing database
-- would otherwise keep the definition it already has.
--
-- Proved by apps/api/scripts/check-upgrade-path.py: every sampled earlier commit now reaches the same
-- catalogs as a database built at head.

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

-- The index that must be REPLACED rather than created-if-absent: an install that applied the pre-edit
-- version has the widened one, and IF NOT EXISTS would leave it there.
DROP INDEX IF EXISTS uq_shortage_open_name;
DROP INDEX IF EXISTS uq_shortage_items_name_key;
CREATE UNIQUE INDEX uq_shortage_items_name_key
  ON shortage_items (branch_id, kind, name_key)
  WHERE NOT is_deleted AND medication_id IS NULL AND status IN ('open', 'ordered');
