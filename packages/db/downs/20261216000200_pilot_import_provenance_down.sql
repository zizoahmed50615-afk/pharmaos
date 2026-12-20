-- 20261216000200_pilot_import_provenance_down.sql
-- Remove the two provenance columns and the partial index over them. The index is
-- dropped explicitly rather than left to the column drop, so the down reads as what
-- it does on a database where the column was added by hand.
DROP INDEX IF EXISTS idx_medications_import_job;
ALTER TABLE medications
    DROP COLUMN IF EXISTS source_row,
    DROP COLUMN IF EXISTS import_job_id;
