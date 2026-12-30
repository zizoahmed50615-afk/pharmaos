-- Manual inverse for 20261230009000 (a reversal is dated in the open period).
--
-- Restores both functions to the text 20261230000400 and 20261226000600 created. The data this
-- migration produced - reversals dated in a later month than the row they correct, and carrying a
-- different drawer - stays as it is: those rows are corrections that were posted, and moving them
-- back would be editing a ledger to match a guard. So this restores the rules and says nothing
-- about the rows already written.

CREATE OR REPLACE FUNCTION expenses_respect_the_closed_period()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    closed_start DATE;
    closed_end   DATE;
BEGIN
    IF NEW.reverses_expense_id IS NOT NULL THEN
        RETURN NEW;
    END IF;

    SELECT period_start, period_end INTO closed_start, closed_end
      FROM accounting_periods
     WHERE branch_id = NEW.branch_id
       AND status = 'closed'
       AND NEW.expense_date BETWEEN period_start AND period_end
     LIMIT 1;

    IF closed_start IS NOT NULL THEN
        RAISE EXCEPTION
            'the period % to % is closed: a new expense cannot be dated into it. Date it in the '
            'open period, or reverse the row that is already there',
            closed_start, closed_end;
    END IF;

    RETURN NEW;
END;
$$;

-- `expenses_reversal_paired` is restored by re-running the function body in
-- 20261226000600_expenses_are_a_ledger.sql, which is immutable and still holds it verbatim.
