-- 20261225000400 — a cash payment to a distributor is a drawer movement, not only a ledger row.
--
-- THE DEFECT, MEASURED. supplier_ledger_entries records that money was paid to a supplier and
-- nothing else. cash_movements — the table the drawer's expected cash is built from — had no
-- supplier reason in its closed set, and supplier_ledger_entries had no cash_session_id, so a cash
-- payment wrote one row and left the till untouched. The drawer still expected the notes at close,
-- the shift closed short by exactly the payment, and the shortfall was frozen against the cashier
-- who handed the money over: cash_sessions.discrepancy, the `cash_discripancy` alert and the staff
-- profile's `total_difference` all read that one frozen column. Every cash delivery, every
-- pharmacy, from the first day.
--
-- WHY A MOVEMENT AND NOT A PAYMENTS ROW. payments is the customer money ledger: its source check
-- requires invoice_id or return_id (widened to customer_ledger_entries.ledger_entry_id in
-- 20261208000500), so a supplier payment would need a fourth nullable FK and a constraint rewrite
-- on a table that is append-only. cash_movements already IS "cash in or out of the drawer outside a
-- sale", already enters expected_cash, and already sits behind the one drawer choke point
-- (lock + require_drawer_covers). A supplier payment is exactly that, so it gets a reason code
-- rather than a second ledger.
--
-- WHY THE LINK COLUMN. The two rows are one payment, and a movement with no ledger row (or a ledger
-- row with no movement) is the defect in a new shape: cash out of the till with the debt still
-- owed, or the debt reduced with the till untouched. The foreign key makes the movement unable to
-- point at nothing, the unique index makes a retry unable to book the same payment twice, and
-- chk_cash_movement_supplier_link makes the reason and the link inseparable in both directions.

ALTER TABLE cash_movements
    ADD COLUMN IF NOT EXISTS supplier_ledger_entry_id UUID REFERENCES supplier_ledger_entries(id);

COMMENT ON COLUMN cash_movements.supplier_ledger_entry_id IS
    'The supplier_ledger_entries row this movement settles. Set on supplier_payment movements and '
    'on nothing else, so one payment is one cash movement and neither can exist without the other. '
    'NULL on every other movement.';

-- One payment, one movement. A retried request, a second hand-written insert, or a bug that posts
-- twice meets this index instead of a drawer that is out by the payment.
CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_movements_supplier_entry
    ON cash_movements (supplier_ledger_entry_id)
    WHERE supplier_ledger_entry_id IS NOT NULL;

-- THE REASON CODE IS THE DRAWER'S OWN CLOSED SET, SO IT IS WIDENED HERE RATHER THAN BYPASSED.
-- The old constraint is dropped and rebuilt with `supplier_payment` added to the out reasons; the
-- in reasons and the three existing out reasons are unchanged, so every row that was legal before
-- this migration is still legal after it and no NOT VALID pass is needed.
ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_reason;

ALTER TABLE cash_movements
    ADD CONSTRAINT chk_cash_movement_reason CHECK (
        (direction = 'in'  AND reason_code IN ('float_topup', 'owner_deposit', 'other_in'))
        OR (direction = 'out'
            AND reason_code IN ('safe_drop', 'change_purchase', 'other_out', 'supplier_payment'))
    );

-- THE HALF THAT MUST NOT EXIST. A supplier_payment movement must name the ledger row it settles,
-- and a movement that names one must be a supplier_payment. Without this the FK alone would allow a
-- `safe_drop` pointing at a supplier entry (a payment that reduces the debt and hides in a generic
-- outflow) and the CHECK alone would allow a supplier_payment pointing at nothing.
ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_supplier_link;

ALTER TABLE cash_movements
    ADD CONSTRAINT chk_cash_movement_supplier_link CHECK (
        (reason_code = 'supplier_payment'
            AND direction = 'out'
            AND supplier_ledger_entry_id IS NOT NULL)
        OR (reason_code <> 'supplier_payment' AND supplier_ledger_entry_id IS NULL)
    );
