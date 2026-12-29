-- Preserve what the sale knew when it resolved VAT. TRUE means a tax profile
-- was resolved (including a legitimate zero rate); FALSE means none was found.
-- Older invoices stay NULL. Neither today's profile nor a zero tax amount can
-- establish what happened at the time of sale. No default and no backfill.
ALTER TABLE invoices ADD COLUMN IF NOT EXISTS tax_profile_resolved BOOLEAN;
