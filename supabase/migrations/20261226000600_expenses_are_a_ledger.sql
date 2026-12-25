-- 20261226000600 — an expense is a ledger row: it is reversed, never edited or deleted
--
-- The two financial guards (20261212001200 DELETE, 20261212001700 UPDATE) list six
-- ledgers and `expenses` is in neither. So the one table a pharmacist touches by hand
-- every day was the only money table in the schema with no protection at all:
-- `PATCH /finance/expenses/{id}` rewrote `amount` in place, and `DELETE` set
-- `is_deleted`, which took the row out of every total with nothing behind it. A rent
-- expense of 4,000 corrected to 400 leaves a P&L that agrees with itself and with
-- nothing else, and a deleted one leaves a drawer that is short by exactly the row
-- that vanished - the same hole the delete guard was written for.
--
-- The rule is the family's existing rule, applied here: a financial row says what
-- happened, and a correction is a REVERSING ENTRY, never an edit and never a delete.
-- Two layers, the same shape as the other ledgers:
--   1. triggers that fire for every role, owner included;
--   2. `expenses` added to the two guard functions' table lists.
--
-- WHY A TRIGGER AND NOT A CHECK. The rule is about a PAIR of rows - this reversal
-- negates that expense, once, in the same branch, category, day and drawer - and a
-- row-level CHECK cannot see another row. The pairing is therefore enforced in one
-- place, `expenses_reversal_paired()`, and the net is not computed anywhere: every
-- dimension a report groups by is FORCED equal to the original's, so the existing
-- SUM(amount) nets to zero in the branch total, the category roll-up, the day's P&L
-- and the drawer's expected cash without a single new subtraction to keep in step.
--
-- `is_deleted` stays on the table and is frozen from here on. Rows soft-deleted
-- before this migration keep their flag and stay excluded from every total, which is
-- why the pairing trigger REFUSES to reverse one: the row is already out of the
-- totals, and a reversal would subtract it a second time.

ALTER TABLE expenses
    ADD COLUMN reverses_expense_id UUID REFERENCES expenses(id),
    ADD COLUMN reversal_reason VARCHAR(500);

-- `amount > 0` was the right rule for an expense and the wrong rule for a ledger: a
-- reversal is the same expense with the opposite sign. Zero is not a correction, and
-- it stays refused.
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS chk_expenses_amount_positive;
ALTER TABLE expenses
    ADD CONSTRAINT chk_expenses_amount_nonzero CHECK (amount <> 0);

-- One reversal per expense, and no reversal of a reversal (the second half is the
-- trigger's, because it needs the original row to answer).
CREATE UNIQUE INDEX uq_expenses_one_reversal ON expenses(reverses_expense_id)
    WHERE reverses_expense_id IS NOT NULL;

-- The pairing, in one place. A reversal must be the exact negative of the row it
-- reverses and must carry that row's branch, currency, category, date, method and
-- drawer - so every grouping a report uses nets to zero, and a caller cannot produce
-- a reversal that nets in the branch total but not in the category roll-up.
CREATE OR REPLACE FUNCTION expenses_reversal_paired()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    orig expenses%ROWTYPE;
BEGIN
    -- A NEGATIVE EXPENSE IS A CORRECTION AND MUST SAY WHAT IT CORRECTS. With the sign rule
    -- relaxed to `amount <> 0`, a negative row with no pointer would be a reduction with no
    -- origin: it would lower every report it touched and point at nothing. Refusing only the
    -- PAIRED case would be backwards - the pair is the part that can be checked.
    IF NEW.reverses_expense_id IS NULL THEN
        IF NEW.amount < 0 THEN
            RAISE EXCEPTION
                'a negative expense is a correction and must name the row it reverses: this row has no origin';
        END IF;
        RETURN NEW;
    END IF;
    -- And a row that claims to be a reversal has to BE one. A positive amount carrying a pointer
    -- is an ordinary expense wearing a correction's link, and the unique index would then refuse
    -- the real reversal of that expense.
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
    IF NEW.branch_id IS DISTINCT FROM orig.branch_id
       OR NEW.currency_code IS DISTINCT FROM orig.currency_code
       OR NEW.expense_category_id IS DISTINCT FROM orig.expense_category_id
       OR NEW.expense_date IS DISTINCT FROM orig.expense_date
       OR NEW.payment_method IS DISTINCT FROM orig.payment_method
       OR NEW.cash_session_id IS DISTINCT FROM orig.cash_session_id THEN
        RAISE EXCEPTION
            'a reversal of % must carry its branch, currency, category, date, method and drawer: a reversal that lands in another bucket nets in one report and not the other',
            orig.id;
    END IF;
    IF NEW.reversal_reason IS NULL OR btrim(NEW.reversal_reason) = '' THEN
        RAISE EXCEPTION 'a reversal of % must say why', orig.id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_expenses_reversal_paired
    BEFORE INSERT ON expenses
    FOR EACH ROW EXECUTE FUNCTION expenses_reversal_paired();

-- The two guards. `forbid_financial_delete()` is reused as it stands; the update
-- guard is replaced only to give `expenses` its own row in the CASE, and the rest of
-- its body is the 20261212001700 text unchanged.
CREATE OR REPLACE FUNCTION forbid_financial_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    mutable TEXT[];
BEGIN
    mutable := CASE TG_TABLE_NAME
        WHEN 'invoices' THEN bookkeeping || ARRAY['customer_id', 'status', 'created_at']
        WHEN 'invoice_items' THEN bookkeeping || ARRAY['unit_cost']
        WHEN 'purchase_items' THEN bookkeeping || ARRAY['qty_received']
        -- A description is not money: it explains the row and cannot move a total.
        -- Every column that can move a total is frozen, `is_deleted` included - an
        -- expense leaves the ledger by being reversed, never by disappearing.
        WHEN 'expenses' THEN bookkeeping || ARRAY['description']
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;

DROP TRIGGER IF EXISTS trg_expenses_no_delete ON expenses;
CREATE TRIGGER trg_expenses_no_delete
    BEFORE DELETE ON expenses
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_delete();

DROP TRIGGER IF EXISTS trg_expenses_no_update ON expenses;
CREATE TRIGGER trg_expenses_no_update
    BEFORE UPDATE ON expenses
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_update();

-- Defense in depth, the same as the other ledgers: the application role may not even
-- ask. UPDATE stays granted because the trigger decides which columns may move.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        REVOKE DELETE ON expenses FROM app_user;
        GRANT UPDATE ON expenses TO app_user;
    END IF;
END;
$$;
