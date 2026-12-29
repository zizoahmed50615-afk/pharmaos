-- An import can be reversed, once, while nothing has been sold from it.
--
-- The wizard now imports through POST /catalog/import, which writes real stock. A pharmacy that
-- uploads the wrong file - the wrong branch, a duplicate, a stale export - has one safe move and no
-- way to make it: reversing the import. "Re-import the corrected file" is not that move, because the
-- first import's stock is still on the shelf and the second file's quantities would land on top of
-- it.
--
-- THE CONDITION IS THE WHOLE DESIGN. Reversal is allowed only while every batch the import created
-- is untouched: no sale, no adjustment, no transfer, no write-off, and no status change. The moment
-- one of those batches has been consumed the answer is no, and the reason is not "not allowed" - it
-- is that the stock has moved, so this is no longer a correction of a typo but an inventory
-- adjustment, which belongs in the stocktake path with a reason and a name against it.
--
-- The rows are kept. `reversed_at`/`reversed_by` say who reversed it and when, and
-- `reversed_reason` says why; the batches go to zero rather than being deleted, because a batch row
-- that vanished takes its movement history's subject with it.
--
-- Idempotent: each column is added only when absent.
ALTER TABLE catalog_import_jobs
    ADD COLUMN IF NOT EXISTS reversed_at timestamptz,
    ADD COLUMN IF NOT EXISTS reversed_by uuid REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS reversed_reason text;

-- One import is reversed once. A partial unique index rather than a check, because the column is
-- null for every import that has not been reversed and nulls must not collide.
CREATE UNIQUE INDEX IF NOT EXISTS uq_catalog_import_jobs_reversed_once
    ON catalog_import_jobs (id)
    WHERE reversed_at IS NOT NULL;
