-- 20261223000200_a_reversal_names_the_payment_it_reverses_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. A corrected sale stops being representable. The tenders check goes
-- back to summing EVERY row against the invoice's total, so the moment a correction adds its negative
-- row the invoice's tenders no longer equal what was sold and the COMMIT is refused with "totals 10.00
-- but its tender rows sum to 0.00". A correction path written against this migration fails exactly the
-- way it failed before it: the pharmacist cannot void a sale the way this product's rule says money is
-- corrected. What is NOT lost is the money itself - every reversal row stays in the table, with its
-- amount and its author; only the column that names what each one reverses is dropped, so the ledger
-- keeps the movement and loses the explanation of which payment it was answering.
--
-- Order: the function first (so no trigger is left calling a body that reads a column that is about to
-- disappear), then the index, then the column.

CREATE OR REPLACE FUNCTION assert_invoice_tenders_balance() RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    inv_id    UUID;
    inv_total NUMERIC(12, 2);
    tendered  NUMERIC(12, 2);
BEGIN
    IF TG_TABLE_NAME = 'payments' THEN
        inv_id := NEW.invoice_id;
    ELSE
        inv_id := NEW.id;
    END IF;
    IF inv_id IS NULL THEN
        RETURN NULL;
    END IF;

    SELECT total INTO inv_total FROM invoices WHERE id = inv_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT COALESCE(SUM(amount), 0) INTO tendered
      FROM payments
     WHERE invoice_id = inv_id AND NOT is_deleted;

    IF tendered <> inv_total THEN
        RAISE EXCEPTION
            'invoice % totals % but its tender rows sum to %: a sale must be paid '
            'exactly, so the ledger and the invoice have to agree',
            inv_id, inv_total, tendered
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END $$;

DROP INDEX IF EXISTS uq_payments_one_reversal;
ALTER TABLE payments DROP COLUMN IF EXISTS reverses_payment_id;
