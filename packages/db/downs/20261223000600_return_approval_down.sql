-- 20261223000600_return_approval_down.sql
-- Reverses 20261223000600_return_approval.sql.
--
-- IT REFUSES TO FORGET WHO APPROVED A RETURN. approved_by is the only record that a second person
-- authorised a return, and the constraint this migration adds is what keeps that pair honest.
-- Dropping the columns while any return carries an approver erases the answer to "who let this
-- through", and no other table holds it - the audit ledger records the act only if the writer
-- logged it, which is not a guarantee this reversal can rely on. Refused unless the operator says
-- so:
--
--   SET pharmaos.allow_return_approval_loss = 'on';
--   \i 20261223000600_return_approval_down.sql
--
-- The two CHECK constraints and the partial index are removed with the columns, which is what a
-- reversal means: the rule goes back to living in the service alone.

DO $$
DECLARE
    held BIGINT;
BEGIN
    IF to_regclass('public.returns') IS NULL THEN
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'returns' AND column_name = 'approved_by'
    ) THEN
        RETURN;
    END IF;
    EXECUTE 'SELECT count(*) FROM returns WHERE approved_by IS NOT NULL' INTO held;
    IF held > 0
       AND coalesce(current_setting('pharmaos.allow_return_approval_loss', true), 'off') <> 'on' THEN
        RAISE EXCEPTION
            'refusing to drop returns.approved_by: % return(s) name an approver and nothing else '
            'records who authorised them. Set pharmaos.allow_return_approval_loss = ''on'' to drop '
            'it anyway.', held
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

DROP INDEX IF EXISTS ix_returns_approved_by;

ALTER TABLE returns DROP CONSTRAINT IF EXISTS ck_return_approval_is_separate;
ALTER TABLE returns DROP CONSTRAINT IF EXISTS ck_return_approval_complete;

ALTER TABLE returns
    DROP COLUMN IF EXISTS approved_at,
    DROP COLUMN IF EXISTS approved_by;
