-- Down for 20261212000400_invoice_amount_immutability_hardening.sql
-- Restores the 20261212000100 shape (completed-only guard). Note that shape is
-- the one F-01 bypasses; this down migration exists for reversibility tests, not
-- because the weaker guard is acceptable.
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
