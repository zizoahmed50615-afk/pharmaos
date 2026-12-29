-- 20261216001100_ereceipt_stores_the_document_it_hashed_down.sql
-- Remove the stored document, the hold reason, and the held state.
--
-- Restoring the eight-state status check fails on any row still holding 'held', which
-- is the honest outcome: the old schema had no way to say "waiting on a condition",
-- and deleting those rows to make the constraint fit would discard the receipts the
-- hold exists to protect.
ALTER TABLE ereceipt_queue
    DROP COLUMN IF EXISTS held_reason,
    DROP COLUMN IF EXISTS document_json;

ALTER TABLE ereceipt_queue DROP CONSTRAINT IF EXISTS chk_ereceipt_status;
ALTER TABLE ereceipt_queue
    ADD CONSTRAINT chk_ereceipt_status CHECK (status IN (
        'pending', 'building', 'signed', 'submitting',
        'submitted', 'accepted', 'rejected', 'failed'
    ));
