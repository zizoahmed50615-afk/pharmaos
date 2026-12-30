-- 20261230005000_supplier_payment_allocations_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. The recorded split of a supplier payment across
-- purchase orders, and with it the only record of which branch's money settled
-- which branch's order. After this runs, the per-order "settled" figure goes back
-- to being a rule recomputed at read time (oldest debt first, pooled across every
-- branch), which is the defect this table exists to close: a payment taken in one
-- branch can again appear to settle another branch's invoice, and two readers can
-- again disagree about the same order. The balance itself is unaffected - the
-- ledger was always the truth and this table only explained it - so nothing here
-- is a money total. What is lost is the explanation of one.
--
-- THESE ROWS CANNOT BE RECONSTRUCTED, so the down refuses while any exist. An
-- allocation was a person's choice when the money was taken, not a derivation
-- from other columns; dropping the table would silently replace a record of what
-- happened with a guess that happens to be reproducible. The refusal names the
-- count and the export that makes the rollback possible, so the decision stays
-- with whoever is rolling back rather than with the file.
--
-- The table owns its triggers and indexes: dropping it takes them with it, and the
-- two functions are dropped afterwards because nothing else uses them.

DO $$
DECLARE
    rows_present INTEGER;
BEGIN
    SELECT count(*) INTO rows_present FROM supplier_payment_allocations;
    IF rows_present > 0 THEN
        RAISE EXCEPTION
            'supplier_payment_allocations holds % row(s): the split of real supplier payments '
            'across real purchase orders, including which branch paid for which branch''s order. '
            'Reverting this migration destroys a record that cannot be reconstructed. Export it '
            'first - COPY supplier_payment_allocations TO ''supplier_allocations.csv'' CSV HEADER '
            '- and re-run if that is the decision.', rows_present
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP TABLE IF EXISTS supplier_payment_allocations;
DROP FUNCTION IF EXISTS derive_supplier_allocation_branches();
DROP FUNCTION IF EXISTS forbid_supplier_allocation_mutation();
