-- 20261222000400_customer_payment_allocations_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. The recorded split of a collection across invoices. After this
-- runs, which invoice a payment settled stops being a fact and goes back to being a rule recomputed
-- at read time (oldest document first): two readers can disagree about the same payment, a reversal
-- has nothing to put the debt back on, and a cashier can no longer say "this 500 goes on these two
-- invoices". The balance itself is unaffected - the ledger was always the truth and this table only
-- explained it - so nothing here is a money total. What is lost is the explanation of one.
--
-- THESE ROWS CANNOT BE RECONSTRUCTED, so the down refuses while any exist. An allocation was a
-- person's choice when the money was taken, not a derivation from other columns; dropping the table
-- would silently replace a record of what happened with a guess that happens to be reproducible. The
-- refusal names the count and the export that makes the rollback possible, so the decision stays with
-- whoever is rolling back rather than with the file.
--
-- The table owns its triggers and indexes: dropping it takes them with it, and
-- forbid_allocation_mutation() is dropped afterwards because nothing else uses it.

DO $$
DECLARE
    rows_present INTEGER;
BEGIN
    SELECT count(*) INTO rows_present FROM customer_payment_allocations;
    IF rows_present > 0 THEN
        RAISE EXCEPTION
            'customer_payment_allocations holds % row(s): the split of real collections across '
            'real invoices. Reverting this migration destroys a record that cannot be '
            'reconstructed. Export it first - COPY customer_payment_allocations TO '
            '''allocations.csv'' CSV HEADER - and re-run if that is the decision.', rows_present
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP TABLE IF EXISTS customer_payment_allocations;
DROP FUNCTION IF EXISTS forbid_allocation_mutation();
