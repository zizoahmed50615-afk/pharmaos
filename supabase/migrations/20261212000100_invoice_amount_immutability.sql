-- 20261212000100_invoice_amount_immutability.sql
-- G-01 (master plan v2, item A1): a completed invoice's money is a record, not a
-- draft.
--
-- 20261208000300 closed the split between the header and its lines (subtotal must
-- equal the net of the lines). It does not stop an UPDATE that moves both
-- together: `total = total - 10`, a discount applied after the fact, a line price
-- rewritten with the header adjusted to match. On a device where the till is the
-- only writer, nothing in the product does that (no code path updates invoice
-- amounts after insert) — which is exactly why a database guard belongs here: the
-- difference between a ledger and a spreadsheet is that the ledger refuses.
--
-- Rules:
--   * invoices: on a COMPLETED row, the money columns are immutable
--     (subtotal, discount_amount, tax_amount, total, tendered_amount,
--     change_amount, manual_discount_percent). status may still move
--     completed -> cancelled, and non-money columns (created_at, is_deleted,
--     updated_at, customer_id, ...) are untouched.
--   * invoice_items: on a line of a COMPLETED invoice, the money columns are
--     immutable and the line cannot be deleted. `unit_cost` is NOT money that
--     changed hands (it is the internal cost snapshot the backfill owns), so it
--     stays writable.
--   * INSERT of a line is not blocked: create_sale writes the header (status
--     defaults to 'completed') and then its lines in one transaction. Adding a
--     line after the fact still cannot move the money, because the header guard
--     refuses the matching subtotal/total update and the 20261208000300 invariant
--     refuses a line that does not match the header.
--
-- Correction path is a credit note (returns), which is what the product already
-- does. A deliberate maintenance write (repairing a row written before the
-- invariant existed) uses `SET LOCAL session_replication_role = replica`, the
-- same escape the suite already uses for the legacy-split fixtures.
--
-- Existing rows are not validated: a trigger only fires on new writes.

CREATE OR REPLACE FUNCTION forbid_completed_invoice_amount_change() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'completed' AND (
           NEW.subtotal IS DISTINCT FROM OLD.subtotal
        OR NEW.discount_amount IS DISTINCT FROM OLD.discount_amount
        OR NEW.tax_amount IS DISTINCT FROM OLD.tax_amount
        OR NEW.total IS DISTINCT FROM OLD.total
        OR NEW.tendered_amount IS DISTINCT FROM OLD.tendered_amount
        OR NEW.change_amount IS DISTINCT FROM OLD.change_amount
        OR NEW.manual_discount_percent IS DISTINCT FROM OLD.manual_discount_percent
    ) THEN
        RAISE EXCEPTION
            'invoice % is completed: its amounts are immutable, issue a credit note',
            OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_invoices_amounts_immutable ON invoices;
CREATE TRIGGER trg_invoices_amounts_immutable
    BEFORE UPDATE ON invoices
    FOR EACH ROW EXECUTE FUNCTION forbid_completed_invoice_amount_change();

CREATE OR REPLACE FUNCTION forbid_completed_invoice_line_change() RETURNS trigger AS $$
DECLARE
    v_invoice UUID;
    v_status  VARCHAR(20);
BEGIN
    v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
    SELECT status INTO v_status FROM invoices WHERE id = v_invoice;
    IF v_status = 'completed' THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION
                'invoice % is completed: its lines are immutable, issue a credit note',
                v_invoice
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.line_total IS DISTINCT FROM OLD.line_total
           OR NEW.unit_price IS DISTINCT FROM OLD.unit_price
           OR NEW.quantity IS DISTINCT FROM OLD.quantity
           OR NEW.qty_smallest IS DISTINCT FROM OLD.qty_smallest
           OR NEW.tax_amount IS DISTINCT FROM OLD.tax_amount
           OR NEW.is_deleted IS DISTINCT FROM OLD.is_deleted THEN
            RAISE EXCEPTION
                'invoice % is completed: its lines are immutable, issue a credit note',
                v_invoice
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_invoice_items_immutable ON invoice_items;
CREATE TRIGGER trg_invoice_items_immutable
    BEFORE UPDATE OR DELETE ON invoice_items
    FOR EACH ROW EXECUTE FUNCTION forbid_completed_invoice_line_change();
