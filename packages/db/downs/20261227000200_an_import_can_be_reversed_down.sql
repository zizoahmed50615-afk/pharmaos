-- Manual inverse of 20261227000200_an_import_can_be_reversed.sql.
--
-- Dropping the columns loses the record of which imports were reversed and by whom. The stock
-- movements those reversals posted are NOT touched and cannot be: stock_movements is append-only.
-- So a database that has reversed an import keeps the reversing movements with nothing left to
-- explain them, which is why this is manual.
DROP INDEX IF EXISTS uq_catalog_import_jobs_reversed_once;
ALTER TABLE catalog_import_jobs
    DROP COLUMN IF EXISTS reversed_reason,
    DROP COLUMN IF EXISTS reversed_by,
    DROP COLUMN IF EXISTS reversed_at;
