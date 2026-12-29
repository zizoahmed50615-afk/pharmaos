-- 20261222000300_payment_methods_wallet_and_bank_transfer_down.sql
--
-- WHAT IS LOST BY REVERTING THIS. A counter can no longer record how money actually arrived when it
-- arrived by e-wallet (InstaPay, a telco wallet, a bank app) or by bank transfer. Those are not edge
-- cases in Egypt; a pharmacy that takes them would have to file the money as cash or as card, which
-- makes the drawer's own reconciliation wrong by that amount - and the report would look correct
-- while doing it. The invoice summary loses the two words too, so a day's takings cannot be split
-- by how they were paid even after the fact.
--
-- A ROLLBACK THAT WOULD DESTROY MONEY ROWS STOPS INSTEAD. If any row already uses 'wallet' or
-- 'bank_transfer', re-adding the narrower constraint would fail with a bare check violation, or -
-- worse, if somebody "fixed" it by rewriting the rows - turn InstaPay receipts into cash. This file
-- therefore looks first, names the rows, and refuses. A device that has taken a wallet payment has a
-- decision to make (reclassify those tenders deliberately, or stay on this migration) and that
-- decision is not one a rollback makes by itself.
--
-- THE ORDER OF THE DOWN FILES IS PART OF THIS. chk_ledger_entry_source is also replaced by
-- 20261222000500, which lands after this migration; downs run in reverse, so 000500's down runs
-- first and restores the form THIS migration created, and only then does this file put back the
-- form 20261216000400 created. Restoring the older form here directly would have looked identical on
-- an empty database and failed on a real one.

DO $$
DECLARE
    bad INTEGER;
    sample TEXT;
BEGIN
    SELECT count(*) INTO bad
      FROM payments
     WHERE method IN ('wallet', 'bank_transfer');
    IF bad > 0 THEN
        SELECT string_agg(id::text, ', ' ORDER BY created_at)
          INTO sample
          FROM (SELECT id, created_at FROM payments
                 WHERE method IN ('wallet', 'bank_transfer')
                 ORDER BY created_at LIMIT 20) s;
        RAISE EXCEPTION
            '% payment row(s) were received by e-wallet or bank transfer: %. Reverting this '
            'migration cannot record them, so it stops rather than reclassify money. Decide what '
            'those tenders are, or stay on 20261222000300.', bad, sample
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*) INTO bad FROM returns WHERE refund_method IN ('wallet', 'bank_transfer');
    IF bad > 0 THEN
        RAISE EXCEPTION
            '% return(s) were refunded by e-wallet or bank transfer. Reverting this migration '
            'cannot record them; resolve them first.', bad
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*) INTO bad
      FROM customer_ledger_entries
     WHERE method IN ('wallet', 'bank_transfer');
    IF bad > 0 THEN
        RAISE EXCEPTION
            '% collection(s) arrived by e-wallet or bank transfer. Reverting this migration '
            'cannot record them; resolve them first.', bad
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(*) INTO bad FROM invoices WHERE payment_method IN ('wallet', 'bank_transfer');
    IF bad > 0 THEN
        RAISE EXCEPTION
            '% invoice(s) are summarised as e-wallet or bank transfer. Reverting this migration '
            'cannot record them; resolve them first.', bad
            USING ERRCODE = 'check_violation';
    END IF;
END $$;

ALTER TABLE payments DROP CONSTRAINT IF EXISTS chk_payment_method;
ALTER TABLE payments ADD CONSTRAINT chk_payment_method
    CHECK (method IN ('cash', 'card', 'store_credit', 'credit', 'exchange'));

ALTER TABLE returns DROP CONSTRAINT IF EXISTS chk_return_refund_method;
ALTER TABLE returns ADD CONSTRAINT chk_return_refund_method
    CHECK (refund_method IN ('cash', 'card', 'store_credit'));

ALTER TABLE customer_ledger_entries DROP CONSTRAINT IF EXISTS chk_ledger_entry_source;
ALTER TABLE customer_ledger_entries ADD CONSTRAINT chk_ledger_entry_source
    CHECK (
        (entry_type = 'credit_sale' AND invoice_id IS NOT NULL)
        OR (entry_type = 'return_relief' AND invoice_id IS NOT NULL AND return_id IS NOT NULL)
        OR (entry_type = 'collection' AND method IN ('cash', 'card'))
        OR (entry_type = 'opening_balance' AND invoice_id IS NULL AND return_id IS NULL)
    );

-- The invoice summary constraint did not exist before this migration; it is not restored to a
-- narrower form, it is removed.
ALTER TABLE invoices DROP CONSTRAINT IF EXISTS chk_invoice_payment_method;
