-- 20261222120000_below_cost_sale_policy_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. Two things, and one of them is silent.
--
-- 1. The record of a deliberate loss. below_cost_acknowledgements is the only place that answers
--    "who sold below cost, when, on which product, and how much did we lose" - the figures are
--    frozen at the moment of the sale, from the batch's own cost, so they cannot be recomputed
--    later from anything else. Dropping the table does not delete a report; it deletes the evidence
--    the report was made of.
-- 2. The owner's refusal. settings.refuse_sales_below_cost disappears, so a branch whose owner had
--    set "never below cost, whatever the cashier says" quietly loses that protection: sales below
--    cost become possible again with nothing said at the counter. The choice is erased rather than
--    set back to its default, and nothing in the product will mention it again.
--
-- ACKNOWLEDGEMENTS ALREADY WRITTEN STOP THE ROLLBACK, for the reason the sibling downs give: those
-- rows cannot be reconstructed, so the file refuses while any exist and names the export that makes
-- the rollback possible. An empty table - a device that never acknowledged a below-cost sale - is
-- the case where reverting costs nothing.
--
-- The table owns its trigger and indexes: dropping it takes them with it. The column is dropped
-- last, and ADD COLUMN IF NOT EXISTS in the up means re-applying it is safe.

DO $$
DECLARE
    acknowledged INTEGER;
BEGIN
    SELECT count(*) INTO acknowledged FROM below_cost_acknowledgements;
    IF acknowledged > 0 THEN
        RAISE EXCEPTION
            'below_cost_acknowledgements holds % row(s): the record of deliberate losses, with the '
            'cost figures frozen at the moment of each sale. Reverting this migration destroys a '
            'record that cannot be recomputed. Export it first - COPY below_cost_acknowledgements '
            'TO ''below-cost.csv'' CSV HEADER - and re-run if that is the decision.', acknowledged
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP TABLE IF EXISTS below_cost_acknowledgements;
ALTER TABLE settings DROP COLUMN IF EXISTS refuse_sales_below_cost;
