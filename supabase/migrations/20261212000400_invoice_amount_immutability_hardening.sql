-- 20261212000400_invoice_amount_immutability_hardening.sql
-- F-01 from the adversarial review: the completed-amount guard was written as
-- `IF OLD.status = 'completed'`, which is only true while the row is completed.
-- The bypass is two statements long:
--
--     UPDATE invoices SET status = 'cancelled' WHERE id = ...;   -- allowed
--     UPDATE invoices SET total = 1.00       WHERE id = ...;      -- guard silent
--     UPDATE invoices SET status = 'completed' WHERE id = ...;    -- allowed
--
-- and the invoice is back to `completed` with a rewritten total. Confirmed
-- against a real row (INV-ATK-0001, 30.00 -> 1.00, status completed).
--
-- The fix is not a bigger list of statuses, it is the right invariant: an
-- invoice that has been ISSUED (completed or cancelled) has final amounts, and
-- a cancelled invoice never returns to completed — the correction path is a new
-- sale, not a status flip. The line guard gets the same treatment, so a cancelled
-- invoice's lines are as final as a completed one's.
--
-- Legitimate transitions stay open: completed -> cancelled keeps working (a
-- cancellation is a state change, not an amount change), and non-money columns
-- (created_at, is_deleted, customer_id, updated_at) are untouched.

CREATE OR REPLACE FUNCTION forbid_completed_invoice_amount_change() RETURNS trigger AS $$
BEGIN
    IF OLD.status IN ('completed', 'cancelled') AND (
           NEW.subtotal IS DISTINCT FROM OLD.subtotal
        OR NEW.discount_amount IS DISTINCT FROM OLD.discount_amount
        OR NEW.tax_amount IS DISTINCT FROM OLD.tax_amount
        OR NEW.total IS DISTINCT FROM OLD.total
        OR NEW.tendered_amount IS DISTINCT FROM OLD.tendered_amount
        OR NEW.change_amount IS DISTINCT FROM OLD.change_amount
        OR NEW.manual_discount_percent IS DISTINCT FROM OLD.manual_discount_percent
    ) THEN
        RAISE EXCEPTION
            'invoice % is %: its amounts are final, issue a credit note or a new sale',
            OLD.id, OLD.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'cancelled' AND NEW.status = 'completed' THEN
        RAISE EXCEPTION
            'invoice % is cancelled and cannot return to completed — issue a new sale',
            OLD.id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION forbid_completed_invoice_line_change() RETURNS trigger AS $$
DECLARE
    v_invoice UUID;
    v_status  VARCHAR(20);
BEGIN
    v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
    SELECT status INTO v_status FROM invoices WHERE id = v_invoice;
    IF v_status IN ('completed', 'cancelled') THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION
                'invoice % is %: its lines are final, issue a credit note',
                v_invoice, v_status
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.line_total IS DISTINCT FROM OLD.line_total
           OR NEW.unit_price IS DISTINCT FROM OLD.unit_price
           OR NEW.quantity IS DISTINCT FROM OLD.quantity
           OR NEW.qty_smallest IS DISTINCT FROM OLD.qty_smallest
           OR NEW.tax_amount IS DISTINCT FROM OLD.tax_amount
           OR NEW.is_deleted IS DISTINCT FROM OLD.is_deleted THEN
            RAISE EXCEPTION
                'invoice % is %: its lines are final, issue a credit note',
                v_invoice, v_status
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;
