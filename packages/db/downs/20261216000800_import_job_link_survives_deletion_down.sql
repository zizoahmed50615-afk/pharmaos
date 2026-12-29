-- 20261216000800_import_job_link_survives_deletion_down.sql
-- Put the import-job foreign key back to NO ACTION, which is the shape it had when
-- the column was added: deleting a job that any product still points at is refused.
--
-- That refusal is the behaviour the migration removed, and restoring it restores the
-- operator's problem - housekeeping a job list either fails or, with a cascade, takes
-- the catalogue with it. Stated here so the reverse pass is a decision rather than a
-- surprise.
ALTER TABLE medications
    DROP CONSTRAINT IF EXISTS medications_import_job_id_fkey;

ALTER TABLE medications
    ADD CONSTRAINT medications_import_job_id_fkey
    FOREIGN KEY (import_job_id) REFERENCES catalog_import_jobs (id);
