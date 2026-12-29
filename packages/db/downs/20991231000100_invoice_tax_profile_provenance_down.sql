-- Manual inverse. Roll the application back before running this file.
-- Keeping the additive column is safer for an application-only rollback: running
-- this inverse discards only the newly recorded provenance, never the tax ledger.
ALTER TABLE invoices DROP COLUMN tax_profile_resolved;
