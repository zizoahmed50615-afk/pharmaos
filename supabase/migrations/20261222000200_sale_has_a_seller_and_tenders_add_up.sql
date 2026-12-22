-- 20261222000200 — a sale always has a seller, and its tenders always add up
--
-- Two invariants the product already relies on and the database did not hold:
--
-- 1. invoices.created_by names the person who sold the sale. Every per-person
--    read (20261222000100), the audit trail and the receipt all depend on it, and
--    the column is nullable, so nothing stopped a row from having no seller.
--
--    THE BACKFILL IS NOT A GUESS. A sale that landed in a drawer has a cashier on
--    that drawer (cash_sessions.cashier_id), so the seller is recoverable exactly.
--    A row with no drawer cannot be resolved from the data, and inventing a
--    seller for it would be worse than leaving it: the constraint is therefore
--    added ONLY when no such row exists, and the rows that blocked it are named in
--    the migration's warning so somebody can go and settle them by hand.
--
-- 2. invoice.total equals the sum of its tender rows. The write path guarantees it
--    (create_sale writes the invoice and one payment row per tender in the same
--    transaction) and nothing else did: a direct INSERT could leave an invoice
--    whose money the ledger does not explain, and the reports would then disagree
--    with the drawer by exactly that invoice.
--
--    The check is a DEFERRED constraint trigger, because the invoice is inserted
--    before its tender rows and the two must be allowed to be inconsistent inside
--    the transaction that creates them. Converted invoices are NOT exempt: an
--    opening balance is a customer_ledger_entries row, not an invoice, so an
--    invoice with no tenders is a defect to find rather than a category to exclude.
--    Rows that already exist are reported, not silently accepted: this migration
--    refuses to fail on them (a device that has been trading cannot roll its
--    history back), but it prints them so they can be corrected by a reversing
--    entry, and every write from here on is checked.

-- 1) Backfill the seller from the drawer the sale landed in.
--    The money-row update guard (20261212001700) freezes every column of an
--    invoice except a named few; a backfill is exactly the case it does not cover,
--    so the triggers are off for this one statement and back on immediately.
ALTER TABLE invoices DISABLE TRIGGER USER;
UPDATE invoices i
   SET created_by = cs.cashier_id
  FROM cash_sessions cs
 WHERE i.cash_session_id = cs.id
   AND i.created_by IS NULL;
ALTER TABLE invoices ENABLE TRIGGER USER;

-- 2) The constraint, only if every row now has a seller. Otherwise say which rows
--    do not, and leave the column as it is: a NOT NULL that cannot be satisfied
--    would fail the migration on a device that has been trading.
DO $$
DECLARE
    missing INTEGER;
    sample TEXT;
BEGIN
    SELECT COUNT(*) INTO missing FROM invoices WHERE created_by IS NULL;
    IF missing = 0 THEN
        ALTER TABLE invoices ALTER COLUMN created_by SET NOT NULL;
    ELSE
        SELECT string_agg(id::text, ', ' ORDER BY created_at)
          INTO sample
          FROM (SELECT id, created_at FROM invoices WHERE created_by IS NULL
                ORDER BY created_at LIMIT 20) s;
        RAISE WARNING
            'invoices.created_by is still NULL on % row(s): %. No seller can be '
            'recovered for these (they belong to no drawer). The NOT NULL constraint '
            'was NOT added; resolve them and re-run this migration.', missing, sample;
    END IF;
END $$;

-- 3) invoice.total = SUM(payments.amount), checked at COMMIT.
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
        -- A refund line belongs to a return, not an invoice: nothing to check here.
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

DROP TRIGGER IF EXISTS trg_invoices_tenders_balance ON invoices;
CREATE CONSTRAINT TRIGGER trg_invoices_tenders_balance
    AFTER INSERT OR UPDATE ON invoices
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION assert_invoice_tenders_balance();

DROP TRIGGER IF EXISTS trg_payments_invoice_balance ON payments;
CREATE CONSTRAINT TRIGGER trg_payments_invoice_balance
    AFTER INSERT OR UPDATE ON payments
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION assert_invoice_tenders_balance();

-- 4) Report the rows that already disagree, so they are found rather than inherited.
DO $$
DECLARE
    broken INTEGER;
    sample TEXT;
BEGIN
    SELECT COUNT(*) INTO broken
      FROM invoices i
     WHERE NOT i.is_deleted
       AND i.total <> (SELECT COALESCE(SUM(p.amount), 0)
                         FROM payments p
                        WHERE p.invoice_id = i.id AND NOT p.is_deleted);
    IF broken > 0 THEN
        SELECT string_agg(invoice_number, ', ' ORDER BY business_day)
          INTO sample
          FROM (SELECT invoice_number, business_day
                  FROM invoices i
                 WHERE NOT i.is_deleted
                   AND i.total <> (SELECT COALESCE(SUM(p.amount), 0)
                                     FROM payments p
                                    WHERE p.invoice_id = i.id AND NOT p.is_deleted)
                 ORDER BY business_day LIMIT 20) s;
        RAISE WARNING
            '% invoice(s) already disagree with their tender rows: %. They are not '
            'deleted and not rewritten; every write from now on is checked.', broken, sample;
    END IF;
END $$;
