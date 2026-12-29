-- 20261229001200 — down: no recorded due date, no structured terms
--
-- Dropping both loses no money: the debt, its amount and its supplier are untouched. What is lost
-- is the date the pharmacy and the distributor agreed, and ageing goes back to having nothing to
-- compare a day against.
--
-- So this refuses while any entry carries a due date, with the count.

DO $$
DECLARE carried bigint;
BEGIN
    SELECT count(*) INTO carried FROM supplier_ledger_entries WHERE due_date IS NOT NULL;
    IF carried > 0 THEN
        RAISE EXCEPTION
            'refusing to drop due dates: % ledger entr(ies) carry the date the debt was agreed for', carried;
    END IF;
END $$;

ALTER TABLE supplier_ledger_entries
    DROP COLUMN IF EXISTS due_date;

ALTER TABLE suppliers
    DROP CONSTRAINT IF EXISTS chk_suppliers_payment_terms_days;

ALTER TABLE suppliers
    DROP COLUMN IF EXISTS payment_terms_days;
