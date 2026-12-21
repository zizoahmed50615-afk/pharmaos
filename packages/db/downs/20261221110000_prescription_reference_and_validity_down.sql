-- Down migration for 20261221110000_prescription_reference_and_validity.sql
--
-- Reverting drops both facts. What is lost with them, stated rather than discovered:
--   - the reference on every prescription, including the ones already printed (a re-up issues
--     new numbers from a counter that was reset, so a reprinted paper would not match the old
--     one);
--   - the validity stamp, which puts expiry back to a status nothing produces - the defect this
--     migration removed.

DROP INDEX IF EXISTS uq_prescriptions_reference;
DROP INDEX IF EXISTS idx_prescriptions_valid_until;

-- The counter rows go first: the CHECK below no longer knows the kind.
DELETE FROM document_number_counters WHERE doc_type = 'prescription';

ALTER TABLE document_number_counters DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order'));

ALTER TABLE prescriptions DROP COLUMN IF EXISTS valid_until;
ALTER TABLE prescriptions DROP COLUMN IF EXISTS reference;
