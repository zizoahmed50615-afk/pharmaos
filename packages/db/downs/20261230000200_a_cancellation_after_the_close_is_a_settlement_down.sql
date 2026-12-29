-- Manual inverse for 20261230000200 (a cancellation after the close is a settlement).
--
-- THE JUDGEMENT. Dropping these columns does not lose the cancellation - the row, its
-- reason, its performer and its total all stay. What it loses is the NUMBER: `CXL-YYYYMMDD-NNNN`
-- is the only identity a settlement has, the counter that issued it is deleted below, and a
-- re-applied migration would start numbering again from the rows it can see. A number that
-- gets reissued points two documents at one identity, which is the failure the whole numbering
-- rule exists to prevent.
--
-- So this refuses while any cancellation carries a settlement number, and says how many. The
-- operator who accepts that knowingly says so in the same transaction:
--
--     BEGIN;
--     SET LOCAL pharmaos.allow_guard_reversal = 'yes';
--     \i packages/db/downs/20261230000200_a_cancellation_after_the_close_is_a_settlement_down.sql
--     COMMIT;

DO $$
DECLARE
    numbered BIGINT;
BEGIN
    IF current_setting('pharmaos.allow_guard_reversal', true) = 'yes' THEN
        RETURN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = 'invoice_cancellations'
                     AND column_name = 'settlement_number') THEN
        RETURN;
    END IF;
    SELECT count(*) INTO numbered FROM invoice_cancellations WHERE settlement_number IS NOT NULL;
    IF numbered > 0 THEN
        RAISE EXCEPTION
            'refusing to drop the settlement columns while % cancellation(s) carry a settlement '
            'number: the number is the only identity those documents have, and re-applying the '
            'migration would reissue it. Re-run with '
            'SET LOCAL pharmaos.allow_guard_reversal = ''yes'' to accept that knowingly.',
            numbered;
    END IF;
END;
$$;

DROP INDEX IF EXISTS ix_invoice_cancellations_business_day;
DROP INDEX IF EXISTS uq_invoice_cancellations_settlement_number;

ALTER TABLE invoice_cancellations DROP COLUMN IF EXISTS cost_amount;
ALTER TABLE invoice_cancellations DROP COLUMN IF EXISTS tax_amount;
ALTER TABLE invoice_cancellations DROP COLUMN IF EXISTS subtotal;
ALTER TABLE invoice_cancellations DROP COLUMN IF EXISTS business_day;
ALTER TABLE invoice_cancellations DROP COLUMN IF EXISTS settlement_number;

-- The allocator's kind list goes back to the nine kinds 20261229001000 closed it at, and the
-- counter rows for the kind go with it: a counter for a kind no document uses is a number
-- waiting to be reissued.
ALTER TABLE document_number_counters DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer',
                        'purchase_receipt', 'expense', 'cash_movement', 'supplier_payment'));
DELETE FROM document_number_counters WHERE doc_type = 'settlement';
