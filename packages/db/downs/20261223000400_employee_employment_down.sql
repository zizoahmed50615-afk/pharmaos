-- 20261223000400_employee_employment_down.sql
-- Reverses 20261223000400_employee_employment.sql.
--
-- IT REFUSES TO DESTROY A RECORD A PERSON ENTERED. The table holds two kinds of row:
-- record_source = 'account_backfill', which the up migration derived from users and which can be
-- derived again; and record_source = 'recorded', which a person typed - a hire date, a job title,
-- a status with the date it took effect. Nothing else in the tree holds those values, so dropping
-- the table while any recorded row exists erases work that cannot be rebuilt. The drop is refused
-- unless the operator says out loud that the employment record is expendable:
--
--   SET pharmaos.allow_employment_record_loss = 'on';
--   \i 20261223000400_employee_employment_down.sql
--
-- The touch trigger and the two partial indexes go with the table. The account columns the
-- backfill read (users.account_status, users.created_at) are untouched: this migration only read
-- them.

DO $$
DECLARE
    held BIGINT;
BEGIN
    IF to_regclass('public.employee_employment') IS NULL THEN
        RETURN;
    END IF;
    SELECT count(*) INTO held FROM employee_employment WHERE record_source = 'recorded';
    IF held > 0
       AND coalesce(current_setting('pharmaos.allow_employment_record_loss', true), 'off') <> 'on' THEN
        RAISE EXCEPTION
            'refusing to drop employee_employment: % row(s) were entered by a person and cannot be '
            'rebuilt. Set pharmaos.allow_employment_record_loss = ''on'' to drop them anyway.', held
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

DROP TABLE IF EXISTS employee_employment;
