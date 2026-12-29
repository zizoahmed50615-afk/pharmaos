-- A product must survive the deletion of the import job that created it.
--
-- medications.import_job_id was added nullable with no ON DELETE action, so
-- deleting a job row is refused while any product still points at it - and a job
-- that imported 30,000 items has 30,000 pointers. Housekeeping a job list would
-- either fail or, with CASCADE, take the pharmacy's catalogue with it.
--
-- SET NULL is the floor, not the mechanism: import jobs are kept, because the
-- row is the only record of what was imported, when, and by whom. This exists so
-- that an operator's explicit delete cannot fail and cannot cascade.
--
-- A cleared link means "imported, record no longer kept", which is NOT the same
-- as "entered by hand" (never imported). Any screen that shows provenance has to
-- say the difference; the column alone cannot.
ALTER TABLE medications
  DROP CONSTRAINT IF EXISTS medications_import_job_id_fkey;

ALTER TABLE medications
  ADD CONSTRAINT medications_import_job_id_fkey
  FOREIGN KEY (import_job_id) REFERENCES catalog_import_jobs (id) ON DELETE SET NULL;
