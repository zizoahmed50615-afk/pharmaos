-- Down for 20261228000300. The view and the index go with the column; nothing else was changed.
DROP VIEW IF EXISTS medications_fold_disagreements;
DROP INDEX IF EXISTS idx_medications_search_vector_fold;
ALTER TABLE medications DROP COLUMN IF EXISTS search_vector_fold;
