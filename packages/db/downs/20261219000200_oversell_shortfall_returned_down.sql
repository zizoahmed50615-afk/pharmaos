-- Reverse of 20261219000200_oversell_shortfall_returned.
ALTER TABLE oversell_variances DROP CONSTRAINT IF EXISTS chk_oversell_returned_within_shortfall;
ALTER TABLE oversell_variances DROP COLUMN IF EXISTS shortfall_returned;
