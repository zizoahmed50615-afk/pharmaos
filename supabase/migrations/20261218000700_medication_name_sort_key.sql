-- The catalogue list is ordered by a column that is not on the screen.
--
-- GET /catalog/medications ordered the unfiltered list by medications.trade_name,
-- the ENGLISH name. The screen's first column - the one a pharmacist reads down
-- to find a drug - is the Arabic trade name (falling back to the trade name when
-- a row has no Arabic name, which is what the identity cell renders). So the
-- order behind the list was invisible on the page: the rows looked shuffled, and
-- every search abandoned because "it isn't there" was this.
--
-- The key has to be the string that is actually displayed, and it has to fold the
-- way a reader's eye does: أ/إ/آ/ٱ are the same letter as ا at the counter, ة is
-- ه, ى is ي, and Arabic-Indic digits are digits. arabic_search_fold() already
-- encodes exactly those rules for search and is covered by
-- tests/test_wave3_arabic_search.py; reusing it means ordering and searching can
-- never disagree about what two names are.
--
-- STORED, not an expression index, for the same measured reason name_ar_squash
-- is STORED (20261210001200): re-evaluating the fold for 27,617 rows on every
-- page is a per-row function call the planner cannot avoid, while a stored column
-- is one index read.
ALTER TABLE medications
    ADD COLUMN IF NOT EXISTS name_sort_key TEXT
        GENERATED ALWAYS AS (
            arabic_search_fold(coalesce(nullif(btrim(trade_name_ar), ''), trade_name))
        ) STORED;

COMMENT ON COLUMN medications.name_sort_key IS
  'Sort key for the catalogue list: arabic_search_fold() of the name the row displays '
  '(trade_name_ar when it has one, trade_name otherwise). Read-only.';

-- The list always filters is_deleted = false, so the index carries the same
-- predicate: a partial index on the rows the page can actually return.
CREATE INDEX IF NOT EXISTS idx_medications_name_sort_key
    ON medications (name_sort_key)
    WHERE is_deleted = false;
