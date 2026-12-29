-- 20261216001200_ereceipt_validation_states_down.sql
-- Put the status set back to the states 20261216001100 left behind - no 'validated',
-- no 'invalid' - and put the one-receipt-per-invoice rule back the way it was.
--
-- Both restorations refuse rather than discard: the state check fails on a row still
-- holding 'validated' or 'invalid', and the unique index fails on a re-issue, because
-- the old schema could describe only one receipt row per invoice. Deleting either to
-- make the reverse pass fit would throw away the verdicts and the re-issues that the
-- two migrations exist to record.
DROP INDEX IF EXISTS idx_ereceipt_queue_awaiting_verdict;
DROP INDEX IF EXISTS ereceipt_queue_invoice_original_key;

ALTER TABLE ereceipt_queue DROP CONSTRAINT IF EXISTS chk_ereceipt_status;
ALTER TABLE ereceipt_queue
    ADD CONSTRAINT chk_ereceipt_status CHECK (status IN (
        'pending', 'building', 'signed', 'submitting',
        'submitted', 'accepted', 'rejected', 'failed', 'held'
    ));

CREATE UNIQUE INDEX IF NOT EXISTS uq_ereceipt_receipt_invoice
    ON ereceipt_queue(invoice_id)
    WHERE document_type = 'receipt' AND NOT is_deleted;
