-- 20261229001500 — down: a cheque waits until it clears
--
-- Dropping this table loses the state of every cheque that is still out, and the link from each
-- cleared cheque to the payment row it wrote. The ledger rows themselves stay (they are the money,
-- and a cleared cheque's payment is a real payment), but nothing would say which of them came from a
-- cheque, or which cheques were never collected at all.
--
-- So it refuses while any cheque is on the record, with the count and how many are still out.

DO $$
DECLARE total bigint; still_out bigint;
BEGIN
    SELECT count(*), count(*) FILTER (WHERE status = 'under_collection')
      INTO total, still_out
      FROM supplier_cheques;
    IF total > 0 THEN
        RAISE EXCEPTION
            'refusing to drop supplier_cheques: % cheque(s) on the record, % still under collection',
            total, still_out;
    END IF;
END $$;


-- The ledger's fifth entry type goes with the table: a row of that kind would be a reversal no
-- cheque owns once the cheques are gone, so the down refuses while one exists and then narrows the
-- three constraints back to what they were at 20261218000400.
DO $$
DECLARE orphaned bigint;
BEGIN
    SELECT count(*) INTO orphaned FROM supplier_ledger_entries
     WHERE entry_type = 'supplier_payment_reversal' AND NOT is_deleted;
    IF orphaned > 0 THEN
        RAISE EXCEPTION
            'refusing to narrow the ledger entry types: % cheque reversal row(s) would lose their kind',
            orphaned;
    END IF;
END $$;

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_type;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_type CHECK (
        entry_type IN ('purchase_invoice', 'supplier_payment', 'opening_balance', 'purchase_return')
    );

-- Back to the width it had, which is safe only because the check above refused while a 25-character
-- kind exists.
ALTER TABLE supplier_ledger_entries
    ALTER COLUMN entry_type TYPE VARCHAR(24);

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_sign;

ALTER TABLE supplier_ledger_entries
    ADD CONSTRAINT chk_supplier_ledger_entry_sign CHECK (
        (entry_type = 'purchase_invoice' AND amount > 0)
        OR (entry_type = 'supplier_payment' AND amount < 0)
        OR (entry_type = 'opening_balance' AND amount <> 0)
        OR (entry_type = 'purchase_return' AND amount < 0)
    );

ALTER TABLE supplier_ledger_entries
    DROP CONSTRAINT IF EXISTS chk_supplier_ledger_entry_source;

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
    );

DROP TRIGGER IF EXISTS trg_supplier_cheques_are_records ON supplier_cheques;
DROP FUNCTION IF EXISTS supplier_cheques_are_records();
DROP TABLE IF EXISTS supplier_cheques;
