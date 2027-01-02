-- Manual inverse for 20270101030000 (a batch says where its cost came from).
--
-- Drops the column and the check with it. Nothing is lost that this migration created: the column
-- records provenance, and a database without it is a database that never recorded any. The prices
-- themselves stay exactly where they were - this migration never wrote one.
ALTER TABLE medication_batches DROP CONSTRAINT IF EXISTS chk_batches_cost_source;
ALTER TABLE medication_batches DROP COLUMN IF EXISTS cost_source;
