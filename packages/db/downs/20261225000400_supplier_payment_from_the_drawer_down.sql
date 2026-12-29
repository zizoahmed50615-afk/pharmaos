-- down for 20261225000400_supplier_payment_from_the_drawer.sql
--
-- Removes exactly what the up created, in the reverse order: the two constraints, then the unique
-- index, then the column.
--
-- IT REFUSES RATHER THAN SILENTLY ORPHANING. A supplier_payment movement is the record that money
-- left the till for a distributor; dropping the column would leave a drawer outflow with nothing
-- saying where the cash went, and a rollback that quietly rewrites what a closed shift's frozen
-- figures were built from is worse than a failed rollback. So if any such movement exists this
-- down stops with a sentence naming the count. The rows are real money: reversing them is a
-- compensating movement, not a schema change.

DO $$
DECLARE
    paid_movements BIGINT;
BEGIN
    SELECT count(*) INTO paid_movements
    FROM cash_movements
    WHERE reason_code = 'supplier_payment';

    IF paid_movements > 0 THEN
        RAISE EXCEPTION
            'refusing to roll back 20261225000400: % cash_movements row(s) are supplier payments. '
            'They record cash that left a drawer for a distributor, so dropping the column would '
            'leave the outflow with no explanation. Reverse them with compensating movements first.',
            paid_movements;
    END IF;
END
$$;

ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_supplier_link;

ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_reason;

ALTER TABLE cash_movements
    ADD CONSTRAINT chk_cash_movement_reason CHECK (
        (direction = 'in'  AND reason_code IN ('float_topup', 'owner_deposit', 'other_in'))
        OR (direction = 'out' AND reason_code IN ('safe_drop', 'change_purchase', 'other_out'))
    );

DROP INDEX IF EXISTS uq_cash_movements_supplier_entry;

ALTER TABLE cash_movements DROP COLUMN IF EXISTS supplier_ledger_entry_id;
