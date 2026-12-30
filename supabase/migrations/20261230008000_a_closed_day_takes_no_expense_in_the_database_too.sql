-- 20261230008000 — a closed day takes no new expense in the database too
--
-- THE ASYMMETRY THIS CLOSES, measured 30 Dec 2026 on the assembled tree. Two rules stand on the same
-- column, `expenses.expense_date`, and they were doubled differently:
--
--   the MONTH (plan ٥.٣)  `expense_service._refuse_a_closed_period`  AND  this family's trigger
--                         `trg_expenses_respect_the_closed_period` (20261230000400), because - in
--                         that migration's own words - "a write path that never loads the service
--                         still cannot date a row into a month somebody signed".
--   the DAY   (plan ٣.٧)  `expense_service._refuse_a_closed_day`, which asks
--                         `cashier_service.document_day_is_closed` - and nothing else. No trigger
--                         anywhere in supabase/migrations guarded it.
--
-- So the same class of write was refused for a month and allowed for a day, and the day is the more
-- local and more frequently closed of the two: a drawer closes every night, a month when somebody
-- signs it. Written straight to the table on a fresh database migrated from this tree, an expense
-- dated into a closed day of an OPEN month was accepted, while the same row inside a closed month was
-- refused. The argument for doubling the month rule applies to the day rule verbatim; an asymmetry
-- nobody wrote down is how the next lane doubles the wrong one.
--
-- IT MIRRORS THE SERVICE, DELIBERATELY AND EXACTLY. `document_day_is_closed` answers "was this day
-- announced by a count?" as: the branch had drawers on that day, and every one of them is closed. A
-- day with no drawer at all was never announced, so nothing is being rewritten and the trigger stays
-- out of the way. The expense's own `cash_session_id` is not consulted, because the service does not
-- consult it for an expense either - the two must answer the same question or the pair becomes a
-- second rule rather than one rule in two places.
--
-- THE REVERSAL IS EXEMPT, like its month twin: `NEW.reverses_expense_id IS NOT NULL` returns before
-- the check. A correcting entry carries the original's own date on purpose - it is the row a closed
-- day accepts, and refusing it would leave the day's reported total with no way to be corrected.

CREATE OR REPLACE FUNCTION expenses_respect_the_closed_day()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    open_drawers INT;
    drawers      INT;
BEGIN
    -- The correcting entry, and only it.
    IF NEW.reverses_expense_id IS NOT NULL THEN
        RETURN NEW;
    END IF;

    SELECT COUNT(*) FILTER (WHERE status = 'open'), COUNT(*)
      INTO open_drawers, drawers
      FROM cash_sessions
     WHERE branch_id = NEW.branch_id
       AND business_day = NEW.expense_date
       AND NOT is_deleted;

    IF drawers > 0 AND open_drawers = 0 THEN
        RAISE EXCEPTION
            'the day % is closed: its drawer was counted and its totals were reported. Date the '
            'expense in the open period, or correct the closed day''s own row with a reversing '
            'entry',
            NEW.expense_date;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_expenses_respect_the_closed_day ON expenses;
CREATE TRIGGER trg_expenses_respect_the_closed_day
    BEFORE INSERT ON expenses
    FOR EACH ROW EXECUTE FUNCTION expenses_respect_the_closed_day();

COMMENT ON FUNCTION expenses_respect_the_closed_day() IS
    'The database half of plan ٣.٧, mirroring cashier_service.document_day_is_closed the way 20261230000400 mirrors period_service.period_is_closed for plan ٥.٣. Reversals are exempt: they carry the original date on purpose.';
