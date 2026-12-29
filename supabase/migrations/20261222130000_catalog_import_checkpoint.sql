-- 20261222130000_catalog_import_checkpoint.sql
-- An import that can be resumed, because the one it has is a single 22-minute transaction.
--
-- Why this exists: the real workbook is 33,374 rows. Staging them, normalizing them and releasing
-- them all happened inside ONE transaction that ended when the whole file had landed. A laptop
-- that sleeps, a process that is killed, a machine that reboots: all of it rolled back, and the
-- pharmacy started its first-day import again from zero. `is_interrupted` could already tell the
-- screen that the import had died, but the only action it could offer was "start again".
--
-- What is recorded here is where the import got to, so a resume can continue instead of restart:
--
--   staging_batch_id  the catalog batch this job is filling. A resume finds the same batch rather
--                     than creating a second one for the same file.
--   staged_rows       how many rows of the source are already committed into it. It is a display
--                     figure and a cheap cross-check; the authoritative high-water mark is
--                     MAX(catalog_batch_rows.row_number) for the batch, which is the number a
--                     resume actually continues from. Two records of one fact would be a bug, so
--                     the column is described as what it is: the last figure the job wrote down.
--
-- Duplicates are impossible rather than avoided: catalog_batch_rows already carries
-- uq_catalog_batch_rows UNIQUE (batch_id, row_number), so a chunk written twice cannot land twice
-- even if a resume guessed its position wrong.

ALTER TABLE catalog_import_jobs
    ADD COLUMN IF NOT EXISTS staging_batch_id UUID REFERENCES catalog_batches(id),
    ADD COLUMN IF NOT EXISTS staged_rows INTEGER NOT NULL DEFAULT 0;

COMMENT ON COLUMN catalog_import_jobs.staging_batch_id IS
    'The catalog batch this job is filling. A resumed import continues this batch instead of '
    'staging the same file a second time. NULL until the first chunk has been written.';

COMMENT ON COLUMN catalog_import_jobs.staged_rows IS
    'Rows of the source committed into staging_batch_id at the last checkpoint. Display and '
    'cross-check only: the resume continues from MAX(catalog_batch_rows.row_number), which is the '
    'figure the rows themselves prove.';

-- A resume asks "is there a batch for this file that has not released yet"; that is a lookup by
-- checksum over the batches that are still in flight, which is a small set but not an indexed one.
CREATE INDEX IF NOT EXISTS idx_catalog_batches_in_flight
    ON catalog_batches (source_checksum)
    WHERE NOT is_deleted AND status <> 'released';
