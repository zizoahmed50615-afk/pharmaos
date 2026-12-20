-- The ASCII search key as a stored generated column on medications.
--
-- Why a key and not the folded Arabic text: pg_trgm takes word characters from the
-- database ctype, so on a database created with LOCALE 'C' - what initdb produces
-- with the builtin provider, and with the ICU provider when no --locale is given -
-- show_trgm on an Arabic name is empty and similarity is 0. The key is ASCII, so it
-- gives the same trigrams under every contract. Measured on PG17, same cluster:
-- show_trgm of the key scores 14 trigrams / 0.800 similarity for بانادول against
-- بنادول under builtin/C, ICU ar-EG/C and ICU ar-EG/C.UTF-8 alike.
--
-- Why generated and STORED: a derived value that every writer must remember to
-- recompute is the defect this project keeps finding. A generated column cannot go
-- stale, and adding it computes every existing row, so the "backfill" is the ALTER.
-- Measured over the 21,168-row catalog: 21,168 non-null keys after the ALTER.
--
-- A generated column cannot reference another generated column (PostgreSQL refuses
-- it), so the key is computed in one expression from trade_name_ar, which is what
-- pharmaos_search_key does - it calls arabic_search_fold internally, so the folding
-- rules still have exactly one implementation.
--
-- The threshold is NOT here: it is 0.52, chosen from his workbook (worst true
-- misspelling 0.538, best different-name pair 0.500 over 33,033 names), and the
-- query passes it explicitly. The % operator's default of 0.3 sits inside the
-- different-name distribution and would return other medicines.
ALTER TABLE medications
    ADD COLUMN IF NOT EXISTS name_ar_key TEXT
        GENERATED ALWAYS AS (pharmaos_search_key(coalesce(trade_name_ar, ''))) STORED;

COMMENT ON COLUMN medications.name_ar_key IS
  'ASCII, locale-independent search key for the Arabic trade name. Read-only. The '
  'similarity layer matches on this with an explicit threshold of 0.52.';

-- Partial on NOT is_deleted, like the other search indexes, because every search
-- query carries that predicate.
CREATE INDEX IF NOT EXISTS idx_medications_name_ar_key_trgm
    ON medications USING GIN (name_ar_key gin_trgm_ops)
    WHERE NOT is_deleted;
