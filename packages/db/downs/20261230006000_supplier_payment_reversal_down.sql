-- 20261230006000 down — take the pointer and the reason back off the ledger.
--
-- WHAT IS LOST, AND WHAT IS NOT. A reversal that a CHEQUE owns keeps its whole story without these
-- columns: supplier_cheques holds the reversal (bounce_entry_id), the payment it undid
-- (ledger_entry_id) and the reason (bounce_reason). A reversal that a person recorded from the
-- payment screen has no other home - the pointer and the reason ARE the record - so the down
-- refuses while one exists rather than deleting the only account of which payment came back and
-- why.
--
-- The source check goes back to what 20261229001500 left - a reversal is a cheque and nothing
-- else - and the drawer's two checks go back to what 20261225000400 left, verbatim, because a down
-- that restores something slightly different is a second migration in disguise.

DO $$
DECLARE
    unowned INTEGER;
BEGIN
    SELECT count(*) INTO unowned
      FROM supplier_ledger_entries e
     WHERE e.entry_type = 'supplier_payment_reversal'
       AND NOT e.is_deleted
       AND NOT EXISTS (
           SELECT 1 FROM supplier_cheques c WHERE c.bounce_entry_id = e.id
       );
    IF unowned > 0 THEN
        RAISE EXCEPTION
            '% supplier_payment_reversal row(s) were recorded from the payment screen, and the '
            'pointer and the reason on those rows are the only record of which payment came back '
            'and why. Export them first - COPY (SELECT * FROM supplier_ledger_entries WHERE '
            'entry_type = ''supplier_payment_reversal'') TO ''supplier_reversals.csv'' CSV HEADER '
            '- and re-run if that is the decision.', unowned
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

DROP TRIGGER IF EXISTS trg_supplier_reversal_checks ON supplier_ledger_entries;
DROP FUNCTION IF EXISTS check_supplier_reversal();
DROP INDEX IF EXISTS uq_supplier_ledger_one_reversal;

ALTER TABLE supplier_ledger_entries DROP CONSTRAINT IF EXISTS chk_supplier_reversal_reason;

-- The columns go only after the refusal above: with no screen-recorded reversal left, every
-- remaining row is a cheque's and the cheque still holds both facts.
ALTER TABLE supplier_ledger_entries DROP COLUMN IF EXISTS reversal_reason;
ALTER TABLE supplier_ledger_entries DROP COLUMN IF EXISTS reverses_entry_id;

-- The source check back to 20261229001500's shape: a reversal is a cheque's, with no pointer.
ALTER TABLE supplier_ledger_entries DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_source;
ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_source CHECK (
        (entry_type = 'purchase_invoice' AND purchase_order_id IS NOT NULL)
        OR (entry_type = 'supplier_payment' AND method IN ('cash', 'bank', 'cheque'))
        OR (entry_type = 'opening_balance' AND purchase_order_id IS NULL)
        OR (
            entry_type = 'purchase_return'
            AND purchase_return_id IS NOT NULL
            AND purchase_order_id IS NULL
        )
        OR (
            entry_type = 'supplier_payment_reversal'
            AND method = 'cheque'
            AND purchase_order_id IS NULL
        )
    );

-- The drawer's two checks back to 20261225000400, verbatim. Safe in this order: no
-- supplier_payment_reversal movement can exist unless a screen-recorded reversal does, and the
-- refusal above means none does - a cheque bounce never touches a drawer.
ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_reason;
ALTER TABLE cash_movements
    ADD CONSTRAINT chk_cash_movement_reason CHECK (
        (direction = 'in' AND reason_code IN ('float_topup', 'owner_deposit', 'other_in'))
        OR (
            direction = 'out'
            AND reason_code IN ('safe_drop', 'change_purchase', 'other_out', 'supplier_payment')
        )
    );

ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_supplier_link;
ALTER TABLE cash_movements
    ADD CONSTRAINT chk_cash_movement_supplier_link CHECK (
        (
            reason_code = 'supplier_payment'
            AND direction = 'out'
            AND supplier_ledger_entry_id IS NOT NULL
        )
        OR (reason_code <> 'supplier_payment' AND supplier_ledger_entry_id IS NULL)
    );
