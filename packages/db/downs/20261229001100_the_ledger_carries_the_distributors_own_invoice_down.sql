-- 20261229001100 — down: the ledger does not carry the distributor's invoice
--
-- The debt, its amount and its supplier are untouched; what is lost is the number the distributor's
-- statement quotes, and matching goes back to amount and date - which is how two deliveries on one
-- day get confused.
--
-- So this refuses while any entry carries an invoice number, with the count.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM supplier_ledger_entries WHERE supplier_invoice_number IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the distributor invoice: % ledger entr(ies) carry one, and their statements would stop matching', carried;
    END IF;
END $$;

DROP INDEX IF EXISTS uq_supplier_ledger_entries_invoice;

ALTER TABLE supplier_ledger_entries
    DROP COLUMN IF EXISTS supplier_invoice_date,
    DROP COLUMN IF EXISTS supplier_invoice_number;
