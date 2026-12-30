-- 20261230006000 — a supplier payment reversal names the payment it undoes, and says why
--
-- WHAT THIS ADDS, AND WHY IT IS NOT A SECOND SHAPE. 20261229001500 introduced
-- `supplier_payment_reversal` for one case - a cheque that cleared and came back - and its rows
-- carry neither of the two facts a reversal needs: WHICH payment it undoes (the link lives on
-- supplier_cheques.bounce_entry_id, outside the ledger) and WHY (the reason lives in the cheque's
-- own bounce_reason). A second path that writes the same type for a cash or bank payment would
-- then mean two different things by one word: one kind of reversal a reader can follow and one
-- they cannot. So the type gets both facts here, they are required, and the cheque path is taught
-- to fill them (supplier_service.bounce_cheque now calls the same writer the payment screen uses).
--
-- THE POINTER IS BACKFILLED FOR THE ROWS THAT ALREADY EXIST, AND THE CHEQUE KNOWS BOTH FACTS:
-- supplier_cheques holds the reversal (bounce_entry_id) and the payment it undid (ledger_entry_id),
-- and its bounce_reason is the why. The backfill is IDEMPOTENT - both statements are guarded by
-- `IS NULL` - so running this file twice changes nothing the second time, which is the only kind
-- of backfill a migration may carry.
--
-- A ROW WHOSE CHEQUE CARRIED NO REASON KEEPS NULL AND IS REPORTED, not given an invented one: the
-- reason constraint is added NOT VALID when such a row exists, so every new reversal must state a
-- reason while the old ones stay exactly as the writer left them.

ALTER TABLE supplier_ledger_entries
    ADD COLUMN IF NOT EXISTS reverses_entry_id UUID REFERENCES supplier_ledger_entries(id),
    ADD COLUMN IF NOT EXISTS reversal_reason VARCHAR(200);

-- The ledger is append-only for every role, so the window below is the only way to fill a column
-- on rows that already exist. It is opened for these two statements and closed again immediately.
ALTER TABLE supplier_ledger_entries DISABLE TRIGGER USER;

UPDATE supplier_ledger_entries e
   SET reverses_entry_id = c.ledger_entry_id
  FROM supplier_cheques c
 WHERE c.bounce_entry_id = e.id
   AND e.entry_type = 'supplier_payment_reversal'
   AND e.reverses_entry_id IS NULL
   AND c.ledger_entry_id IS NOT NULL;

UPDATE supplier_ledger_entries e
   SET reversal_reason = left(btrim(c.bounce_reason), 200)
  FROM supplier_cheques c
 WHERE c.bounce_entry_id = e.id
   AND e.reversal_reason IS NULL
   AND c.bounce_reason IS NOT NULL
   AND length(btrim(c.bounce_reason)) >= 3;

ALTER TABLE supplier_ledger_entries ENABLE TRIGGER USER;

-- A REVERSAL WITH NO POINTER CANNOT BE READ, so it must not survive this migration. Checked before
-- the constraint rather than after it: the refusal names the rows and what to do about them, where
-- a bare constraint violation would name a row id nobody can look up.
DO $$
DECLARE
    orphans INTEGER;
BEGIN
    SELECT count(*) INTO orphans
      FROM supplier_ledger_entries
     WHERE entry_type = 'supplier_payment_reversal'
       AND reverses_entry_id IS NULL
       AND NOT is_deleted;
    IF orphans > 0 THEN
        RAISE EXCEPTION
            '% supplier_payment_reversal row(s) name no payment and no cheque owns them, so this '
            'migration cannot say which payment they undid. Name them first: SELECT id, created_at '
            'FROM supplier_ledger_entries WHERE entry_type = ''supplier_payment_reversal'' AND '
            'reverses_entry_id IS NULL.', orphans
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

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
            AND reverses_entry_id IS NOT NULL
            AND method IN ('cash', 'bank', 'cheque')
            AND purchase_order_id IS NULL
            AND purchase_return_id IS NULL
        )
    );

-- The reason is mandatory on a reversal and forbidden everywhere else, so the column has exactly
-- one meaning and a reader never has to guess whether it applies.
DO $$
DECLARE
    unexplained INTEGER;
BEGIN
    SELECT count(*) INTO unexplained
      FROM supplier_ledger_entries
     WHERE entry_type = 'supplier_payment_reversal'
       AND (reversal_reason IS NULL OR length(btrim(reversal_reason)) < 3)
       AND NOT is_deleted;
    IF unexplained > 0 THEN
        RAISE WARNING
            '% supplier_payment_reversal row(s) have no reason: the cheque they came from carried '
            'none. The constraint is added NOT VALID, so every new reversal must state one while '
            'these stay as the writer left them.', unexplained;
    END IF;
END $$;

ALTER TABLE supplier_ledger_entries DROP CONSTRAINT IF EXISTS chk_supplier_reversal_reason;
ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_reversal_reason CHECK (
        (
            entry_type = 'supplier_payment_reversal'
            AND reversal_reason IS NOT NULL
            AND length(btrim(reversal_reason)) >= 3
        )
        OR (entry_type <> 'supplier_payment_reversal' AND reversal_reason IS NULL)
    ) NOT VALID;

-- One reversal per payment, enforced by the database rather than by a service check a second
-- caller could forget.
CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_ledger_one_reversal
    ON supplier_ledger_entries (reverses_entry_id)
    WHERE reverses_entry_id IS NOT NULL;

-- THE INVARIANTS A CHECK CANNOT SEE, because they are about the row being pointed at.
CREATE OR REPLACE FUNCTION check_supplier_reversal() RETURNS trigger AS $$
DECLARE
    parent_type      VARCHAR(32);
    parent_supplier  UUID;
    parent_branch    UUID;
    parent_amount    DECIMAL(14, 2);
BEGIN
    IF NEW.entry_type <> 'supplier_payment_reversal' THEN
        RETURN NEW;
    END IF;

    SELECT e.entry_type, e.supplier_id, e.branch_id, e.amount
      INTO parent_type, parent_supplier, parent_branch, parent_amount
      FROM supplier_ledger_entries e
     WHERE e.id = NEW.reverses_entry_id;

    IF parent_type IS NULL THEN
        RAISE EXCEPTION 'supplier payment reversal: no ledger entry %', NEW.reverses_entry_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF parent_type <> 'supplier_payment' THEN
        RAISE EXCEPTION
            'supplier payment reversal: entry % is a %, and only a supplier_payment can be reversed',
            NEW.reverses_entry_id, parent_type
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.supplier_id <> parent_supplier THEN
        RAISE EXCEPTION
            'supplier payment reversal: entry % belongs to another supplier', NEW.reverses_entry_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.branch_id <> parent_branch THEN
        RAISE EXCEPTION
            'supplier payment reversal: entry % was paid from another branch', NEW.reverses_entry_id
            USING ERRCODE = 'check_violation';
    END IF;
    -- Full reversal only. A partial one is a new payment in the other direction, and pretending
    -- otherwise would leave the remaining amount a figure nobody recorded.
    IF NEW.amount <> -parent_amount THEN
        RAISE EXCEPTION
            'supplier payment reversal: % does not undo the whole of % (%)',
            NEW.amount, NEW.reverses_entry_id, parent_amount
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SET search_path = public, pg_temp;

DROP TRIGGER IF EXISTS trg_supplier_reversal_checks ON supplier_ledger_entries;
CREATE TRIGGER trg_supplier_reversal_checks
    BEFORE INSERT ON supplier_ledger_entries
    FOR EACH ROW EXECUTE FUNCTION check_supplier_reversal();

-- THE DRAWER HALF. A cash payment took money out of a drawer (20261225000400); its reversal has to
-- put the same money back, or the payable returns while the till stays short by the amount - the
-- mirror image of the defect that migration closed. The reason joins the closed in-set, and the
-- pairing check gets its second arm, so a movement that claims to be a reversal has to name a
-- reversal row and a bare movement cannot claim to be one.
ALTER TABLE cash_movements DROP CONSTRAINT IF EXISTS chk_cash_movement_reason;
ALTER TABLE cash_movements
    ADD CONSTRAINT chk_cash_movement_reason CHECK (
        (
            direction = 'in'
            AND reason_code IN (
                'float_topup', 'owner_deposit', 'other_in', 'supplier_payment_reversal'
            )
        )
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
        OR (
            reason_code = 'supplier_payment_reversal'
            AND direction = 'in'
            AND supplier_ledger_entry_id IS NOT NULL
        )
        OR (
            reason_code NOT IN ('supplier_payment', 'supplier_payment_reversal')
            AND supplier_ledger_entry_id IS NULL
        )
    );
