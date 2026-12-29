-- Manual inverse. Roll the application back before running this file.
--
-- The reversal rows go with the columns that made them a reversal: without
-- reverses_expense_id they are ordinary negative expenses, and leaving them behind
-- would turn a corrected ledger into a set of unexplained negatives. Only the
-- reversal rows are removed - every expense that was never reversed is untouched.
DROP TRIGGER IF EXISTS trg_expenses_reversal_paired ON expenses;
DROP TRIGGER IF EXISTS trg_expenses_no_delete ON expenses;
DROP TRIGGER IF EXISTS trg_expenses_no_update ON expenses;

DELETE FROM expenses WHERE reverses_expense_id IS NOT NULL;  -- allow-destructive: the reversals exist only as pairs, removed together with the pairing

DROP INDEX IF EXISTS uq_expenses_one_reversal;

ALTER TABLE expenses DROP COLUMN reverses_expense_id;  -- allow-destructive: the pairing the columns carried is removed with the triggers above
ALTER TABLE expenses DROP COLUMN reversal_reason;  -- allow-destructive: same

-- Restore the original sign rule, and with it the original update guard's CASE (no
-- `expenses` branch, so every column of an expense is frozen again).
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS chk_expenses_amount_nonzero;
ALTER TABLE expenses
    ADD CONSTRAINT chk_expenses_amount_positive CHECK (amount > 0);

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
