-- ============================================================================================
-- READ THIS BEFORE YOU RUN THIS FILE. MEASURED ON A POPULATED DATABASE, 20 DECEMBER 2026.
--
-- If anyone has been erased while this migration was applied, rolling it back does three things
-- that re-running the migration afterwards does not undo:
--
--   1. IT DELETES THE EVIDENCE. `subject_erasure_events` is dropped below, so the record of who was
--      erased, when, by whom, on what request, what was scrubbed and on what legal basis goes with
--      it. In the proof run: 1 event before the rollback, no table after it.
--   2. IT LEAVES A ROW THAT BLOCKS THE WAY BACK. The erased person returns as a customer with a
--      blank name, and the migration refuses to run again while any customer has one:
--      "pdpl backfill refused: 1 customer row(s) have a blank name." Re-upgrading therefore needs
--      an operator to name a person they were asked to forget, which is the one thing the feature
--      exists to prevent.
--   3. IT BREAKS THE REFERENCE A PATIENT HOLDS. `subject_token` is regenerated on the way back up,
--      so the token the pharmacy told the patient to quote if they write again resolves to nothing.
--      In the proof run the token the patient was given was 3ce0d729; after rollback and re-upgrade
--      the same account carried 109093b2.
--
-- THE SAFE PATH IS NOT THIS FILE. Restore a backup taken before the erasure and re-apply the
-- erasure, or fix forward. If a rollback is forced, run `packages/db/scripts/pdpl-rollback.sh
-- --yes`: it archives the erasure events inside the database and exports them to a file first,
-- then rolls back, names the blank shells with a placeholder, and re-applies the migration, in
-- that order, because the order is what keeps the evidence.
-- ============================================================================================

-- Manual inverse of 20261220000400_pdpl_subject_rights.sql.
-- Roll the application back before running this file: the code that shipped with the
-- migration reads data_subjects, and the pre-migration code reads customers.name.
--
-- THE SHAPE COMES BACK; THE DATA DOES NOT. Every identifier that was erased while this
-- migration was applied is gone from data_subjects by design, so a subject anonymised in the
-- meantime comes back as an unnamed customer row (''). That is not a bug in this inverse -
-- restoring a person we were asked to forget is exactly what must not happen.

-- 1. The account gets its identifiers back, from the subject where there still is one.
ALTER TABLE customers
    ADD COLUMN IF NOT EXISTS name VARCHAR(160),
    ADD COLUMN IF NOT EXISTS phone VARCHAR(32),
    ADD COLUMN IF NOT EXISTS national_id_encrypted BYTEA,
    ADD COLUMN IF NOT EXISTS insurance_number_encrypted BYTEA,
    ADD COLUMN IF NOT EXISTS notes TEXT;

UPDATE customers c
SET name                       = coalesce(s.full_name, ''),
    phone                      = s.phone,
    national_id_encrypted      = s.national_id_encrypted,
    insurance_number_encrypted = s.insurance_number_encrypted,
    notes                      = s.notes
FROM data_subjects s
WHERE s.id = c.subject_id;

ALTER TABLE customers ALTER COLUMN name SET NOT NULL;

CREATE INDEX IF NOT EXISTS idx_customers_name_trgm ON customers
    USING GIN (normalize_arabic(name) gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_customers_phone ON customers(phone)
    WHERE phone IS NOT NULL AND NOT is_deleted;

-- 2. The link and its uniqueness go.
DROP INDEX IF EXISTS uq_customers_subject;
ALTER TABLE customers DROP COLUMN IF EXISTS subject_id;

-- 3. The subject-rights tables go, newest first.
DROP TABLE IF EXISTS subject_access_exports;
DROP TABLE IF EXISTS privacy_retention_runs;
DROP TABLE IF EXISTS privacy_retention_rules;
DROP TRIGGER IF EXISTS trg_subject_erasure_events_immutable ON subject_erasure_events;
DROP FUNCTION IF EXISTS refuse_erasure_event_change();
DROP TABLE IF EXISTS subject_erasure_events;
DROP TABLE IF EXISTS subject_erasure_requests;
DROP TABLE IF EXISTS subject_consents;
DROP TABLE IF EXISTS privacy_notices;
DROP TABLE IF EXISTS data_subjects;
