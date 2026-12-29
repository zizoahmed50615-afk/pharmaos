-- 20261223000500_invoice_cancellation_down.sql
-- Reverses 20261223000500_invoice_cancellation.sql.
--
-- IT REFUSES TO ERASE WHY A SALE WAS UNDONE. invoice_cancellations is the record that an invoice
-- was cancelled, by whom, and who approved it; the invoice row keeps status = 'cancelled' but not
-- the reason, and the approval is nowhere else. Refused while any cancellation is on record unless
-- the operator says so:
--
--   SET pharmaos.allow_cancellation_record_loss = 'on';
--   \i 20261223000500_invoice_cancellation_down.sql
--
-- TWO CONSTRAINTS WIDENED BY THE UP MIGRATION ARE NARROWED AGAIN - stock_movements.movement_type
-- loses 'sale_cancelled' and ereceipt_queue.status loses 'cancelled'. Narrowing is only possible
-- if no row carries the value, so the reversal checks first and says which value and how many rows
-- stand in the way, rather than failing on a constraint error nobody can read. It does not delete
-- those rows to make room: a reversal that quietly removes the stock movement or the receipt of a
-- cancelled sale would be the same erasure in a different table.
--
-- Order: the soundness trigger and its function, then the table (its touch trigger, its append-only
-- triggers, its indexes and its grants go with it), then the append-only function, then the two
-- constraints.

DO $$
DECLARE
    held BIGINT;
BEGIN
    IF to_regclass('public.invoice_cancellations') IS NULL THEN
        RETURN;
    END IF;
    SELECT count(*) INTO held FROM invoice_cancellations;
    IF held > 0
       AND coalesce(current_setting('pharmaos.allow_cancellation_record_loss', true), 'off') <> 'on' THEN
        RAISE EXCEPTION
            'refusing to drop invoice_cancellations: % cancellation(s) are on record with their '
            'reason and approver and nothing else holds them. Set '
            'pharmaos.allow_cancellation_record_loss = ''on'' to drop them anyway.', held
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

DO $$
DECLARE
    held BIGINT;
BEGIN
    IF to_regclass('public.stock_movements') IS NULL THEN
        RETURN;
    END IF;
    SELECT count(*) INTO held FROM stock_movements WHERE movement_type = 'sale_cancelled';
    IF held > 0 THEN
        RAISE EXCEPTION
            'cannot narrow chk_movement_type: % stock movement(s) carry movement_type = '
            '''sale_cancelled''. Reversing the cancellation migration would refuse the movements it '
            'wrote.', held
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

DO $$
DECLARE
    held BIGINT;
BEGIN
    IF to_regclass('public.ereceipt_queue') IS NULL THEN
        RETURN;
    END IF;
    SELECT count(*) INTO held FROM ereceipt_queue WHERE status = 'cancelled';
    IF held > 0 THEN
        RAISE EXCEPTION
            'cannot narrow chk_ereceipt_status: % queued receipt(s) carry status = ''cancelled''. '
            'Reversing the cancellation migration would refuse the receipts it wrote.', held
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

DROP TRIGGER IF EXISTS trg_invoice_cancellation_not_self_approved ON invoice_cancellations;
DROP FUNCTION IF EXISTS assert_invoice_cancellation_is_sound();

DROP TABLE IF EXISTS invoice_cancellations;

DROP FUNCTION IF EXISTS forbid_invoice_cancellation_mutation();

ALTER TABLE stock_movements DROP CONSTRAINT IF EXISTS chk_movement_type;
ALTER TABLE stock_movements
    ADD CONSTRAINT chk_movement_type CHECK (
        movement_type IN (
            'purchase_in', 'sale_out', 'return_in', 'return_out',
            'adjustment', 'quarantine', 'expiry_writeoff', 'transfer_in', 'transfer_out'
        )
    );

ALTER TABLE ereceipt_queue DROP CONSTRAINT IF EXISTS chk_ereceipt_status;
ALTER TABLE ereceipt_queue
    ADD CONSTRAINT chk_ereceipt_status CHECK (status IN (
        'pending', 'building', 'signed', 'submitting',
        'submitted', 'accepted', 'validated', 'invalid', 'rejected', 'failed', 'held'
    ));
