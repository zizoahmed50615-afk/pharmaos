-- 20261216000300_pilot_import_signoff_down.sql
-- Remove the sign-off columns. The sign-off itself is data, and dropping its
-- columns drops it - there is nothing to preserve here that is not the row it
-- belongs to.
ALTER TABLE catalog_import_jobs
    DROP COLUMN IF EXISTS signed_off_at,
    DROP COLUMN IF EXISTS signed_off_by,
    DROP COLUMN IF EXISTS their_figures,
    DROP COLUMN IF EXISTS import_totals;
