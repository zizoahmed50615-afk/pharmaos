-- 20261216000600_supplier_payment_reference.sql
--
-- A place for the number the pharmacist already has in their hand: the
-- distributor's invoice number, a cheque number, a transfer reference.
--
-- Without a column for it the number goes into `note`, where nothing can ever
-- read it: allocation of a payment across the deliveries it settles needs to
-- match on something stable, and free text is not that. Adding the column now
-- costs one nullable field; adding it after a year of notes costs a data
-- migration that guesses which words were invoice numbers.
--
-- Allocation itself is deliberately not built here.

ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS reference VARCHAR(60);

COMMENT ON COLUMN supplier_ledger_entries.reference IS
    'The supplier''s own document number for this entry (invoice, cheque, transfer). Free text, not a foreign key: the number belongs to the supplier''s bookkeeping, not ours.';
