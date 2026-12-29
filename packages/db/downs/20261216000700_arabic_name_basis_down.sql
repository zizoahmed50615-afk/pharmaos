-- 20261216000700_arabic_name_basis_down.sql
-- Drop the provenance column. The backfill it performed goes with the column, so
-- there is nothing to reverse: 'not_applicable' was written into a column that this
-- file removes.
ALTER TABLE medications
    DROP COLUMN IF EXISTS arabic_name_basis;
