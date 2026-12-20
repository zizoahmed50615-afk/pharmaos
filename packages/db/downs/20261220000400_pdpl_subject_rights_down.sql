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
