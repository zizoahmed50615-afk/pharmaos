-- 20261230000100 — six money tables take the family's guard: four that had none, two re-asserted (plan ٣.٦)
--
-- THE STATE THIS FIXES, MEASURED ON THE MIGRATED DATABASE rather than read off a list:
-- `payments`, `stock_movements`, `customer_ledger_entries`, `invoices`, `invoice_items`,
-- `purchase_items` and `expenses` carry the family's two triggers. Four money tables carry
-- neither:
--
--   supplier_ledger_entries  what the pharmacy owes each distributor — no trigger at all, so
--                            one UPDATE rewrites a payable and one DELETE makes a debt vanish
--                            from every statement that sums the ledger.
--   returns                  the credit note — the document the customer and the tax authority
--                            hold. `total`, `tax_amount` and `business_day` were editable.
--   return_items             the credit note's lines, including `unit_cost`, which is what the
--                            P&L costs a returned unit at.
--   cash_sessions            the drawer. Nothing stopped a DELETE of a closed shift, and a
--                            closed shift is the Z report that was printed and signed.
--
-- WHY SIX NAMES WHEN THE PLAN SAID FIVE, AND WHY THAT COUNT WAS WRONG TWICE. The plan counted
-- `expenses` among the five because its PRIVILEGE half was missing; it already had both triggers
-- from 20261226000600. And `cash_movements` was never in the count at all, yet it has been
-- append-only since 20261209000100: `trg_cash_movements_immutable`, BEFORE UPDATE OR DELETE,
-- calling `forbid_ledger_mutation()`, and no migration drops it. So this file carries six names
-- to make one thing true rather than to fix six things: the four that had nothing
-- (supplier_ledger_entries, returns, return_items, cash_sessions) get the pair, and the two that
-- already had it (expenses, cash_movements) get the same pair from the same statement, so the
-- family reads as one rule instead of two eras of it.
--
-- The plan counted `expenses` among the five because the PRIVILEGE half was missing there too: 20261212000300 granted `app_user` DELETE
-- on every table and only six ledgers got it revoked. So the fifth gap is a grant, not a
-- trigger, and this migration closes it in the same place it closes the other four.
--
-- THE RULE IS THE FAMILY'S, UNCHANGED: a money row says what happened; a correction is a
-- REVERSING ENTRY, never an edit and never a delete. Two layers, as everywhere else in this
-- family — a trigger that fires for every role including the owner, and no privilege for the
-- least-privilege application role.
--
-- WHAT MAY STILL MOVE, and why each is a workflow rather than a loophole:
--   returns.approved_by / approved_at   the second approval a credit note can take
--                                       (20261223000600), written after the note exists
--   returns.exchange_credit             the part of the credit applied to a replacement sale
--                                       (WAVE 2 / B19), written when the exchange is settled
--   cash_sessions.{status, closed_at, closed_by, expected_cash, counted_cash, discrepancy,
--                  closing_notes, z_document, idempotency_key, idempotency_fingerprint}
--                                       the CLOSE itself: one one-way transition, open -> closed,
--                                       freezing the figures the Z printed. Reopening is not
--                                       among them, and opening_float is not either.
-- Everything else — every amount, every day, every `is_deleted` — is frozen.

CREATE OR REPLACE FUNCTION forbid_financial_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    mutable TEXT[];
    supplied TEXT[];
    received_more BOOLEAN := FALSE;
BEGIN
    mutable := CASE TG_TABLE_NAME
        WHEN 'invoices' THEN bookkeeping || ARRAY['customer_id', 'status', 'created_at']
        WHEN 'invoice_items' THEN bookkeeping || ARRAY['unit_cost']
        WHEN 'purchase_items' THEN bookkeeping || ARRAY['qty_received']
        -- A description is not money: it explains the row and cannot move a total. Every column
        -- that can move a total is frozen, `is_deleted` included - an expense leaves the ledger by
        -- being reversed, never by disappearing.
        WHEN 'expenses' THEN bookkeeping || ARRAY['description']
        -- The two workflows a credit note has after it is written (20261223000600, B19). The
        -- amounts, the day and the lines stay frozen: a note that could be re-priced is a note
        -- that can be made to agree with any total somebody wants.
        WHEN 'returns' THEN bookkeeping || ARRAY['approved_by', 'approved_at', 'exchange_credit']
        -- The close, and only the close. One one-way transition that freezes the drawer's figures;
        -- `opening_float` and `till_id` are what the shift opened with and do not move.
        WHEN 'cash_sessions' THEN bookkeeping || ARRAY[
            'status', 'closed_at', 'closed_by', 'expected_cash', 'counted_cash', 'discrepancy',
            'closing_notes', 'z_document', 'idempotency_key', 'idempotency_fingerprint',
            -- A drawer opened before its counter was registered is ADOPTED by the till once the
            -- gateway places it (F-06). Only while it is open: `forbid_closed_session_till_change`
            -- (20261212001500) refuses the same column on a closed session, which is the half that
            -- matters - the Z was filed against the counter the close recorded.
            'till_id'
        ]
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    -- A goods-in may write what the delivery brought (20261225000100), and only a goods-in: the row
    -- must gain paid units in the same statement. Asked of the record rather than read off it, so a
    -- table without the column answers false instead of raising (20261226000200).
    IF TG_TABLE_NAME = 'purchase_items'
       AND (to_jsonb(NEW) ? 'qty_received')
       AND (to_jsonb(NEW) ->> 'qty_received')::numeric
           > (to_jsonb(OLD) ->> 'qty_received')::numeric THEN
        received_more := TRUE;
    END IF;

    IF received_more THEN
        supplied := mutable || ARRAY['bonus_quantity', 'discount_amount', 'freight_amount'];
        IF (to_jsonb(NEW) - supplied) = (to_jsonb(OLD) - supplied) THEN
            RETURN NEW;
        END IF;
    END IF;

    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;

-- The triggers, for every role including the owner. `expenses` is in this list as well: its
-- triggers already exist and re-creating them is idempotent, so the five the plan names end up
-- carrying the same pair from the same statement rather than from two different migrations.
DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'supplier_ledger_entries',
        'returns',
        'return_items',
        'cash_sessions',
        'expenses',
        'cash_movements'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('DROP TRIGGER IF EXISTS trg_%s_no_update ON %I', t, t);
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_update BEFORE UPDATE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION forbid_financial_update()', t, t
            );
            EXECUTE format('DROP TRIGGER IF EXISTS trg_%s_no_delete ON %I', t, t);
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_delete BEFORE DELETE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION forbid_financial_delete()', t, t
            );
        END IF;
    END LOOP;
END;
$$;

-- THE PRIVILEGE HALF. 20261212000300 granted app_user SELECT/INSERT/UPDATE/DELETE on every
-- table; the delete guard revoked it on six ledgers. These five are the money tables that were
-- still deletable by the application role, `expenses` among them because it joined the family
-- after the revoke list was written.
DO $$
DECLARE
    t TEXT;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        RETURN;
    END IF;
    FOREACH t IN ARRAY ARRAY[
        'supplier_ledger_entries',
        'returns',
        'return_items',
        'cash_sessions',
        'expenses',
        'cash_movements'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('REVOKE DELETE ON %I FROM app_user', t);
        END IF;
    END LOOP;
    -- These two are insert-only in the application: no workflow updates a credit note's line or
    -- a supplier ledger row after it is written, so the role does not need the privilege either.
    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'return_items') THEN
        EXECUTE 'REVOKE UPDATE ON return_items FROM app_user';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.tables
               WHERE table_schema = 'public' AND table_name = 'supplier_ledger_entries') THEN
        EXECUTE 'REVOKE UPDATE ON supplier_ledger_entries FROM app_user';
    END IF;
END;
$$;
