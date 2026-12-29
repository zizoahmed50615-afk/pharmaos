-- 20261212002200_ddi_review_basis_down.sql
ALTER TABLE ddi_dataset_versions DROP CONSTRAINT IF EXISTS chk_ddi_dataset_review_basis;
ALTER TABLE ddi_dataset_versions DROP COLUMN IF EXISTS review_basis;
