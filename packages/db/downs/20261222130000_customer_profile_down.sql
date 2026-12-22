-- 20261222130000_customer_profile_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. Three things, in order of how much they cost:
--
-- 1. Allergies and chronic conditions, as a whole table. This is health data about named people,
--    entered by a pharmacist so that the next person behind the counter can see it before dispensing.
--    Dropping the table deletes it; there is no copy anywhere else in the schema, and it cannot be
--    reconstructed from any other row.
-- 2. The ability to find a customer by national ID. The ciphertext in data_subjects is untouched, so
--    the number itself is not lost - but with no keyed digest there is nothing to match on, and the
--    only way to find a person by ID becomes decrypting every customer on every keystroke. The digest
--    is recomputable by apps/api/scripts/backfill_national_id_hash.py once this migration is back, so
--    this one is recoverable; the clinical flags are not.
-- 3. Two covering indexes for "this customer's invoices and returns by day"
--    (idx_invoices_customer_day, idx_returns_customer_day). Only the plan changes; the rows do not.
--
-- CLINICAL FLAGS STOP THE ROLLBACK. They are the one thing here that is both unreconstructable and
-- about a person's health, so the file refuses while any row exists and names the export that makes
-- the rollback possible. An empty table is the normal case for a device that never filled a profile.
--
-- Order: the table's own trigger and index go with the table; the unique index is dropped before the
-- column it indexes.

DO $$
DECLARE
    flags INTEGER;
BEGIN
    SELECT count(*) INTO flags FROM customer_clinical_flags;
    IF flags > 0 THEN
        RAISE EXCEPTION
            'customer_clinical_flags holds % row(s): allergies and chronic conditions recorded about '
            'named people, which exist nowhere else. Reverting this migration deletes them. Export '
            'them first - COPY customer_clinical_flags TO ''clinical-flags.csv'' CSV HEADER - and '
            're-run if that is the decision.', flags
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP INDEX IF EXISTS idx_returns_customer_day;
DROP INDEX IF EXISTS idx_invoices_customer_day;
DROP TABLE IF EXISTS customer_clinical_flags;
DROP INDEX IF EXISTS uq_data_subjects_national_id_hash;
ALTER TABLE data_subjects DROP COLUMN IF EXISTS national_id_lookup_hash;
