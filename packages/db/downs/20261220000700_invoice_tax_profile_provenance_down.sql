-- Reverse of 20261220000700_invoice_tax_profile_provenance: the column records which tax
-- profile an invoice was priced under, and dropping it loses that provenance for invoices
-- already written. That is the intended cost of reversing this migration, not an oversight.
ALTER TABLE invoices DROP COLUMN IF EXISTS tax_profile_resolved;
