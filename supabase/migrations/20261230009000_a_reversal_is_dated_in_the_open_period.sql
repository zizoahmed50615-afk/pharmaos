-- 20261230009000 — a reversal is dated in the OPEN period, never back into a signed month
--
-- Part 5, row 5.3. WHAT THIS CHANGES AND WHY. 20261230000400 let a reversal carry the original's
-- own date, so the pair netted to zero inside the closed month. That makes "closed" mean "closed
-- except for corrections": the figure somebody signed on the last day of the month can still move
-- afterwards, and a signature that can be moved is not a signature. The row says the correction is
-- a reversing entry in the OPEN month, so the closed month's total is exactly what was signed,
-- forever, and the open month carries both the reversal and the replacement.
--
-- TWO FUNCTIONS HAVE TO MOVE, not one, and that is the whole shape of this migration:
--
-- 1. `expenses_respect_the_closed_period` had an exemption for reversals (`reverses_expense_id IS
--    NOT NULL` returned early). It is removed: a reversal dated inside a signed month is refused
--    like any other new row. `forbid_financial_update` freezes `expense_date`, so an INSERT is the
--    only door into a month, and this trigger is the lock on it.
--
-- 2. `expenses_reversal_paired` FORCED the reversal to carry the original's `expense_date` and
--    `cash_session_id`, so re-dating a reversal was impossible in the database no matter what the
--    service did. Its rationale - every grouping a report uses nets to zero - is exactly the
--    property the new rule gives up for a closed month, on purpose. So the date and the drawer are
--    required equal ONLY while the original sits in an open period. Branch, currency, category,
--    method, the exact negation, one reversal and a reason all still hold in every case.
--
-- WHAT A CASH REVERSAL DOES NOW. Cash that comes back has to go back into a drawer that is open,
-- because that is where the money physically is. So the reversal of a cash expense from a closed
-- month names the OPEN drawer of the person reversing it, and the service refuses with a sentence
-- naming the missing drawer when there is none. Linking it to the closed shift instead would leave
-- that shift's frozen `expected_cash` and its live recomputation permanently disagreeing by the
-- reversal - a phantom discrepancy on a shift somebody already counted.

CREATE OR REPLACE FUNCTION expenses_reversal_paired()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    orig expenses%ROWTYPE;
    original_in_a_closed_period BOOLEAN := FALSE;
BEGIN
    -- A NEGATIVE EXPENSE IS A CORRECTION AND MUST SAY WHAT IT CORRECTS.
    IF NEW.reverses_expense_id IS NULL THEN
        IF NEW.amount < 0 THEN
            RAISE EXCEPTION
                'a negative expense is a correction and must name the row it reverses: this row has no origin';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.amount >= 0 THEN
        RAISE EXCEPTION
            'this row claims to reverse % but is not negative: a reversal is the exact negative of its original',
            NEW.reverses_expense_id;
    END IF;

    SELECT * INTO orig FROM expenses WHERE id = NEW.reverses_expense_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'expense % reverses a row that does not exist', NEW.id;
    END IF;
    IF orig.reverses_expense_id IS NOT NULL THEN
        RAISE EXCEPTION
            'expense % reverses a reversal: correct a correction by reversing the correction, not by chaining',
            orig.id;
    END IF;
    IF orig.is_deleted THEN
        RAISE EXCEPTION
            'expense % was soft-deleted and is already excluded from every total: reversing it would subtract it twice',
            orig.id;
    END IF;
    IF NEW.amount <> -orig.amount THEN
        RAISE EXCEPTION
            'a reversal of % must be exactly %, not %', orig.id, -orig.amount, NEW.amount;
    END IF;

    -- THE ONE DIMENSION THAT MAY NOW DIFFER, and only for a signed month: the date and the drawer
    -- travel together, because the reversal of a closed month's cash expense is dated in the open
    -- period and paid back into the drawer that is open now.
    SELECT EXISTS (
        SELECT 1 FROM accounting_periods p
         WHERE p.branch_id = orig.branch_id
           AND p.status = 'closed'
           AND orig.expense_date BETWEEN p.period_start AND p.period_end
    ) INTO original_in_a_closed_period;

    IF NEW.branch_id IS DISTINCT FROM orig.branch_id
       OR NEW.currency_code IS DISTINCT FROM orig.currency_code
       OR NEW.expense_category_id IS DISTINCT FROM orig.expense_category_id
       OR NEW.payment_method IS DISTINCT FROM orig.payment_method THEN
        RAISE EXCEPTION
            'a reversal of % must carry its branch, currency, category and method: a reversal that lands in another bucket nets in one report and not the other',
            orig.id;
    END IF;

    IF NOT original_in_a_closed_period
       AND (NEW.expense_date IS DISTINCT FROM orig.expense_date
            OR NEW.cash_session_id IS DISTINCT FROM orig.cash_session_id) THEN
        RAISE EXCEPTION
            'a reversal of % must carry its date and drawer while the original sits in an open period: a reversal that lands in another bucket nets in one report and not the other',
            orig.id;
    END IF;

    IF NEW.reversal_reason IS NULL OR btrim(NEW.reversal_reason) = '' THEN
        RAISE EXCEPTION 'a reversal of % must say why', orig.id;
    END IF;
    RETURN NEW;
END;
$$;

-- No exemption for a reversal any more: it is a new document with its own date, and if that date
-- is inside a signed month it is refused like any other new row.
CREATE OR REPLACE FUNCTION expenses_respect_the_closed_period()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    closed_start DATE;
    closed_end   DATE;
BEGIN
    SELECT period_start, period_end INTO closed_start, closed_end
      FROM accounting_periods
     WHERE branch_id = NEW.branch_id
       AND status = 'closed'
       AND NEW.expense_date BETWEEN period_start AND period_end
     LIMIT 1;

    IF closed_start IS NOT NULL THEN
        RAISE EXCEPTION
            'the period % to % is closed: no expense row, reversal or not, can be dated into it. '
            'Post the reversal in the open period and let it name the row it corrects',
            closed_start, closed_end;
    END IF;

    RETURN NEW;
END;
$$;
