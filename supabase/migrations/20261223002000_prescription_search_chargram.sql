-- 20261223002000_prescription_search_chargram.sql
-- A prescription register that can be asked "whose papers are these" - indexed by the character-gram
-- pair the product already owns, not by a third implementation of it.
--
-- THIS MIGRATION DEFINES NO FUNCTIONS. `arabic_search_fold()`, `arabic_char_phrase()`,
-- `arabic_char_vector()` and `arabic_char_query()` are defined once, by the migration that owns the
-- shared character-gram search (the customer/catalog lane), and this file only builds two generated
-- columns and two indexes on top of them. That ordering is load-bearing: applied before the owning
-- migration, this file fails with "function arabic_char_vector(text) does not exist", which is the
-- correct failure and names the missing dependency.
--
-- WHY NOT A TRIGRAM INDEX. pg_trgm takes its notion of a word character from the database ctype,
-- and on the provider the product ships with (initdb --locale-provider=builtin
-- --builtin-locale=C.UTF-8, PostgreSQL 17.12) it produces NO trigrams for Arabic at all:
-- show_trgm('بانادول') returns {}, 'بانادول' % 'بانادول' is FALSE, similarity is 0. A GIN trgm
-- index there is a full scan wearing an index: at 50,000 rows, 80 kB against a 4312 kB table, all
-- 50,000 rows returned with 45,000 removed by recheck, 63 ms - slower than the sequential scan it
-- replaces. On glibc C.UTF-8 and on ICU ar-EG the same calls work, which is why the dev and test
-- clusters never showed it. (Those figures are the shared search lane's measurement on a scratch
-- PostgreSQL 17.12 built with the builtin/C.UTF-8 provider - the only kind of cluster whose numbers
-- say anything about the shipped product.)
--
-- WHAT THIS ADDS: a character-gram PHRASE index. The folded text is one token per character, so a
-- phrase query is a substring query - the same set ILIKE returns - and a GIN index on it answers a
-- selective search in sub-milliseconds. Measured by the same lane at 50,000 rows: 832 kB, twelve
-- search cases matching ILIKE exactly.
--
-- THE SERVICE KEEPS THE FOLDED ILIKE AS A SECOND PASS, not as an arm of the same disjunction: an
-- unindexed arm inside an OR forces a sequential scan of the whole thing, which would cost the
-- index it is there to use. See services/prescription_service.list_prescriptions.

-- ============================================================================
-- 1) Generated columns. STORED, so no writer can forget them and a raw INSERT or
--    UPDATE outside the application is still searchable.
-- ============================================================================
ALTER TABLE data_subjects
    ADD COLUMN IF NOT EXISTS full_name_char_vector TSVECTOR
        GENERATED ALWAYS AS (arabic_char_vector(full_name)) STORED;

CREATE INDEX IF NOT EXISTS idx_data_subjects_name_char_vector
    ON data_subjects USING GIN (full_name_char_vector);

ALTER TABLE prescriptions
    ADD COLUMN IF NOT EXISTS doctor_name_char_vector TSVECTOR
        GENERATED ALWAYS AS (arabic_char_vector(doctor_name)) STORED;

CREATE INDEX IF NOT EXISTS idx_prescriptions_doctor_name_char_vector
    ON prescriptions USING GIN (doctor_name_char_vector);

COMMENT ON COLUMN data_subjects.full_name_char_vector IS
  'Character-gram phrase index over the folded name: what makes a prescription search by patient '
  'name sub-millisecond on a cluster where pg_trgm has no trigrams for Arabic.';
COMMENT ON COLUMN prescriptions.doctor_name_char_vector IS
  'Character-gram phrase index over the folded doctor name, for the same reason.';
