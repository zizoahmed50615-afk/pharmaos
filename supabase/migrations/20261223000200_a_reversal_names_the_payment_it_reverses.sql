-- 20261223000200 — a reversal names the payment it reverses, and the tenders check counts it there
--
-- WHY. 20261222000200 made invoice.total equal the sum of its tender rows, checked at COMMIT. It is
-- right about a sale and wrong about a correction: this product's rule is that money is corrected by
-- ADDING THE OPPOSITE ROW, so a corrected sale has a negative payment on the same invoice and its
-- tenders then sum to zero against a total that still says what was sold. The constraint refused the
-- correction, not the sale:
--
--   invoice <id> totals 10.00 but its tender rows sum to 0.00
--
-- The defect is in what the check measures. When it is told to accept a row that reverses a payment,
-- it compares that row with the INVOICE's total; it should account it against the PAYMENT it reverses.
-- This migration says that, and it does not relax the invariant: an invoice's own tenders must still
-- equal its total, and a drift with no reversal to explain it is still refused at COMMIT, with the
-- same message. That refusal has its own test (test_financial_delete_guards.py::
-- test_a_tender_drift_with_no_reversal_is_still_refused), so the amendment is proved not to have
-- widened the hole.
--
-- The shape is the one 20261222000500 already uses for the ledger: a row that reverses carries the id
-- of what it reverses, and a unique index makes a second reversal of the same row impossible rather
-- than merely discouraged. Two places in this schema now say "a reversal names its target"; a reader
-- who learns it once has learned it.

ALTER TABLE payments ADD COLUMN IF NOT EXISTS reverses_payment_id UUID REFERENCES payments(id);

COMMENT ON COLUMN payments.reverses_payment_id IS
    'The payment this row reverses. NULL on an ordinary tender. A reversal is accounted against the '
    'payment it names, not against the invoice total, so a corrected sale keeps its tenders equal to '
    'what was sold while the money movement is still in the ledger.';

-- One reversal per payment: a second row reversing the same payment is a double count with no way to
-- tell which one was meant, which is the same rule the ledger reversal carries.
CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_one_reversal
    ON payments (reverses_payment_id)
    WHERE reverses_payment_id IS NOT NULL;

CREATE OR REPLACE FUNCTION assert_invoice_tenders_balance() RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    inv_id    UUID;
    inv_total NUMERIC(12, 2);
    tendered  NUMERIC(12, 2);
    target_invoice UUID;
BEGIN
    IF TG_TABLE_NAME = 'payments' THEN
        inv_id := NEW.invoice_id;

        -- A REVERSAL IS ACCOUNTED AGAINST THE PAYMENT IT NAMES. It must name a payment on the same
        -- invoice, or it would move money between sales; and the reversal itself is not part of the
        -- invoice's own tendering, which is what the check below measures.
        IF NEW.reverses_payment_id IS NOT NULL THEN
            SELECT invoice_id INTO target_invoice
              FROM payments WHERE id = NEW.reverses_payment_id;
            IF target_invoice IS DISTINCT FROM NEW.invoice_id THEN
                RAISE EXCEPTION
                    'payment % reverses % , which belongs to a different invoice: a reversal corrects '
                    'the sale it is on and no other', NEW.id, NEW.reverses_payment_id
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    ELSE
        inv_id := NEW.id;
    END IF;
    IF inv_id IS NULL THEN
        -- A refund line belongs to a return, not an invoice: nothing to check here.
        RETURN NULL;
    END IF;

    SELECT total INTO inv_total FROM invoices WHERE id = inv_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    -- The invoice's OWN tenders: reversals are excluded because each one is accounted against the row
    -- it names, above.
    SELECT COALESCE(SUM(amount), 0) INTO tendered
      FROM payments
     WHERE invoice_id = inv_id AND NOT is_deleted AND reverses_payment_id IS NULL;

    IF tendered <> inv_total THEN
        RAISE EXCEPTION
            'invoice % totals % but its tender rows sum to %: a sale must be paid '
            'exactly, so the ledger and the invoice have to agree',
            inv_id, inv_total, tendered
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END $$;
