-- Reverse of 20261219000100_oversell_variance_cost_source.
ALTER TABLE oversell_variances DROP CONSTRAINT IF EXISTS chk_oversell_cost_batch;
ALTER TABLE oversell_variances DROP CONSTRAINT IF EXISTS chk_oversell_cost_source_value;
ALTER TABLE oversell_variances DROP CONSTRAINT IF EXISTS chk_oversell_cost_source;
ALTER TABLE oversell_variances DROP COLUMN IF EXISTS unit_cost_batch_id;
ALTER TABLE oversell_variances DROP COLUMN IF EXISTS unit_cost_source;
