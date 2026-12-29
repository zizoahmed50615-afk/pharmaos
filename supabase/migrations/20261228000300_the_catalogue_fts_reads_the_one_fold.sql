-- 20261228000300_the_catalogue_fts_reads_the_one_fold.sql
-- THE CATALOGUE'S FULL-TEXT INDEX WAS THE LAST PATH STILL SPEAKING THE OLD FOLD.
--
-- arabic_search_fold() has been the tree's fold since 20261210001200: it folds ؤ to و, ئ to ي and drops a bare
-- ء, and it is what the customer list, the prescription register and the stock list match on. The catalogue's
-- substring and prefix arms already read generated columns built on it (search_squash, name_ar_squash). But
-- search_vector - the FTS arm - is still built from normalize_arabic(), whose translate map is
-- 'أإآٱىة' -> 'اااايه' and which folds neither waw/yeh hamza nor a bare hamza. So a catalogue search typed the
-- way the pack sounds («مومن» for a row stored as «مؤمن 500 مجم») missed through the FTS arm while the same
-- spelling found the row in the stock list. Measured 2026-12-26 on a3441b67.
--
-- WHY A SECOND COLUMN AND NOT A REBUILT search_vector. 20261210001200 said it in as many words: "normalize_arabic()
-- is UNCHANGED. search_vector and every index on it keep [it]", so the FTS path could not drift when the new fold
-- changed. Changing the expression of search_vector would re-key every catalogue row AND the trigram indexes on
-- normalize_arabic(trade_name_ar) that the same function backs, in one step nobody could roll back. A new column
-- with its own index makes the change a thing that can be measured against the old one, row for row, and dropped
-- if it is wrong.
--
-- THE ROWS ARE NOT REWRITTEN BY HAND. A STORED generated column is computed for every existing row by the ALTER
-- itself, so the "backfill" is Postgres doing it once under the table lock, and the verification below re-computes
-- the fold independently and counts the rows where the two disagree.

ALTER TABLE medications
    ADD COLUMN IF NOT EXISTS search_vector_fold TSVECTOR
        GENERATED ALWAYS AS (
            to_tsvector('arabic_simple',
                arabic_search_fold(
                    coalesce(trade_name, '') || ' ' ||
                    coalesce(trade_name_ar, '') || ' ' ||
                    coalesce(scientific_name, '')
                )
            )
        ) STORED;

COMMENT ON COLUMN medications.search_vector_fold IS
  'to_tsvector of arabic_search_fold() of trade_name + trade_name_ar + scientific_name (20261228000300). '
  'The catalogue FTS arm reads this. search_vector stays on normalize_arabic() because its indexes and the '
  'customer trigram indexes share that function; the two columns exist side by side until that re-key has its '
  'own migration. Read-only.';

-- Partial on NOT is_deleted because every catalogue query carries that predicate, and the planner only uses a
-- partial index when it can prove the predicate holds.
CREATE INDEX IF NOT EXISTS idx_medications_search_vector_fold
    ON medications USING GIN (search_vector_fold)
    WHERE NOT is_deleted;

-- A FOLD THAT DISAGREES WITH ITSELF IS NOT A FOLD. This view is the row-for-row check: it recomputes the column
-- from the same expression and reports any row where the stored value differs. A backfill that silently skipped
-- rows would show up here as a count above zero rather than as a search that mysteriously misses.
CREATE OR REPLACE VIEW medications_fold_disagreements AS
SELECT m.id
FROM medications m
WHERE m.search_vector_fold IS DISTINCT FROM
      to_tsvector('arabic_simple',
          arabic_search_fold(
              coalesce(m.trade_name, '') || ' ' ||
              coalesce(m.trade_name_ar, '') || ' ' ||
              coalesce(m.scientific_name, '')
          )
      );

COMMENT ON VIEW medications_fold_disagreements IS
  'Rows whose stored search_vector_fold differs from a fresh computation of the same expression. Empty is the '
  'only acceptable answer; a count above zero means the column and the fold have drifted.';
