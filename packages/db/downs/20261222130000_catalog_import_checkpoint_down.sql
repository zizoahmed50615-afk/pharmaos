-- 20261222130000_catalog_import_checkpoint_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. An interrupted import can no longer be resumed. Without
-- staging_batch_id the job no longer knows which catalog batch it was filling, so the only action the
-- screen can offer is "start again" - the 33,374-row workbook re-staged from zero, on the laptop that
-- just woke up, which is the exact failure this migration existed to remove.
--
-- NOTHING IRREVERSIBLE IS LOST HERE, and that is why this down does not refuse. The staged rows stay
-- in catalog_batch_rows (only the pointer to them goes), and the batch itself is still findable by
-- source_checksum - the index dropped below was an optimisation over a small set, not the only way to
-- ask. So a rollback while an import is in flight costs the resume, not the data: the next import
-- creates a new batch and the old one stays in the table, unreleased and visible.
--
-- The index goes with the columns it was added for: a resume is the only reader of
-- idx_catalog_batches_in_flight.

DROP INDEX IF EXISTS idx_catalog_batches_in_flight;
ALTER TABLE catalog_import_jobs DROP COLUMN IF EXISTS staged_rows;
ALTER TABLE catalog_import_jobs DROP COLUMN IF EXISTS staging_batch_id;
