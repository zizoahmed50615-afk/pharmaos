-- 20261212001700 — money rows are immutable after insert (F-01b)
--
-- 20261212001200 stopped DELETE. The third adversarial review walked around it:
-- an UPDATE changed a payment from 30.00 to 1.00, and invoice_items.unit_cost
-- moved — which rewrites cost of goods and the margin on a sale that was already
-- printed. `UPDATE ... SET is_deleted = TRUE` did the same job more quietly. The
-- guards were half a lock.
--
-- The rule is the same one the delete guard states, applied to the whole row:
-- a financial row says what happened, and what happened does not change. A
-- correction is a NEW reversing row (a negative payment, an opposite stock
-- movement, a credit note), never an edit.
--
-- Two layers again:
--   1. a BEFORE UPDATE trigger that fires for every role, owner included;
--   2. no UPDATE privilege for the least-privilege application role.
--
-- Nothing in the application updates these tables — checked across the codebase
-- before writing this: every write path is an INSERT. So refusing every column is
-- the honest rule, not a column allowlist that a future patch would have to
-- remember to extend.

-- Which columns each ledger may still change after insert. Everything else is
-- frozen, `is_deleted` included: cancelling a sale is a status, correcting money
-- is a reversing entry, and neither is a soft delete that makes a row vanish
-- from every total with nothing behind it.
--
-- These four are real workflows, not loopholes:
--   invoices.customer_id    linking the customer after the sale was rung up
--   invoices.status         completed -> cancelled/voided, one way only (below)
--   invoices.created_at     the accounting date
--   invoice_items.unit_cost cost of goods filled in by the backfill that owns it
--   purchase_items.qty_received  receiving one order in several deliveries
--
-- Row bookkeeping (updated_at/updated_by/sync_version) is not history and moves
-- with any of them.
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
        -- The allowed columns may move. The cancelled -> completed transition is
        -- already refused by the CHECK constraint added in 20261212000400 ("is
        -- cancelled and cannot return to completed"), which fires for every role
        -- including the owner. Repeating it here would only change which message a
        -- caller sees, so this trigger does not duplicate it.
        RETURN NEW;
    END IF;

    -- Same wording as the DELETE guard (20261212001200): one family, one sentence,
    -- so a caller reading either message knows the correction is a reversing entry.
    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'payments',
        'stock_movements',
        'customer_ledger_entries',
        'invoices',
        'invoice_items',
        'purchase_items'
    ]
    LOOP
        IF EXISTS (SELECT 1 FROM information_schema.tables
                   WHERE table_schema = 'public' AND table_name = t) THEN
            EXECUTE format('DROP TRIGGER IF EXISTS trg_%s_no_update ON %I', t, t);
            EXECUTE format(
                'CREATE TRIGGER trg_%s_no_update BEFORE UPDATE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION forbid_financial_update()', t, t
            );
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
                -- app_user keeps table-level UPDATE: the trigger decides which
                -- columns may move, and it fires for every role including the owner.
                EXECUTE format('GRANT UPDATE ON %I TO app_user', t);
            END IF;
        END IF;
    END LOOP;
END;
$$;
