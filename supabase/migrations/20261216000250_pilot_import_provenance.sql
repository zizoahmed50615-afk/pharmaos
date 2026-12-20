-- 20261216000200_pilot_import_provenance.sql
--
-- Where an item came from, so a bad row is never a mystery.
--
-- A pilot import creates tens of thousands of items in one transaction. Three
-- weeks later a pharmacist finds one with the wrong strength, or a duplicate that
-- should have linked, and the only useful question is "which file, which row".
-- That answer has to be stored on the item, not inferred from a job log that has
-- since been pruned.
--
-- Two nullable columns, and NULL means "not from an import" - there is
-- deliberately no source/classification column. A classification beside a
-- foreign key that already classifies drifts the first time a write path sets one
-- and not the other, and a row that claims to be an import with no import is the
-- state nobody can debug.
--
-- source_row is the file's own row number, the same integer the import error
-- names and the review screen shows, so all three point at the same line in the
-- operator's spreadsheet.

ALTER TABLE medications
    ADD COLUMN IF NOT EXISTS import_job_id UUID REFERENCES catalog_import_jobs(id),
    ADD COLUMN IF NOT EXISTS source_row INTEGER;

CREATE INDEX IF NOT EXISTS idx_medications_import_job
    ON medications(import_job_id)
    WHERE import_job_id IS NOT NULL;
