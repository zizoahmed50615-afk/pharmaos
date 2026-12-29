-- 20261229001200 — the due date is recorded at issue, from the terms that were in force
--
-- Part 5, row 5.9. `suppliers.payment_terms` is free text ("30 يوم"), so nothing could turn it into
-- a date, and purchase_service's own comment says why that mattered: "nothing about overdue ...
-- a guessed due date would be a debt the pharmacy does not actually owe on the day it says".
--
-- Two facts are added, and they are deliberately separate:
--   * suppliers.payment_terms_days - the terms as a NUMBER, beside the human label that stays as
--     the label. Free text is not parsed: "30 يوم" and "٣٠ يوم" and "net 30" would each need a
--     parser, and a parser that misreads one supplier's terms dates every invoice from them wrong.
--   * supplier_ledger_entries.due_date - the date computed ONCE, when the debt is written, from the
--     terms in force at that moment. Changing the terms later must not move a due date that has
--     already been agreed: an invoice that was due on 19 January is still due on 19 January.
--
-- NULL due_date means the terms were not recorded (every row written before this migration, and
-- every supplier whose terms nobody has entered). It is not "due today" and not "overdue".

ALTER TABLE suppliers
    ADD COLUMN IF NOT EXISTS payment_terms_days SMALLINT;

ALTER TABLE suppliers
    DROP CONSTRAINT IF EXISTS chk_suppliers_payment_terms_days;
ALTER TABLE suppliers
    ADD CONSTRAINT chk_suppliers_payment_terms_days
    CHECK (payment_terms_days IS NULL OR (payment_terms_days >= 0 AND payment_terms_days <= 365));

ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS due_date DATE;
