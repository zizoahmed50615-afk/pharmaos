-- Accepted is not valid: the outbox gains the state that means the authority judged the receipt,
-- and the state that means it judged it wrong.
--
-- A submission answers 202 with acceptedDocuments, and validation continues afterwards. The final
-- verdict arrives from Get Receipt Details. Until now `accepted` was treated as the good terminal
-- state, so a receipt could be printed as compliant and be marked Invalid an hour later with
-- nothing in the system ever finding out. That is the failure the compliance gate exists to stop.
--
-- `validated` is now the only state that means the Tax Authority accepted the receipt. `invalid`
-- carries the reasons in invalid_reasons and is recovered by re-issuing with a new uuid and
-- referenceOldUUID, which is a different repair from `rejected` (rejected at submission, fixed by
-- correcting the payload).
alter table ereceipt_queue drop constraint if exists chk_ereceipt_status;
alter table ereceipt_queue
  add constraint chk_ereceipt_status CHECK (status IN (
    'pending', 'building', 'signed', 'submitting',
    'submitted', 'accepted', 'validated', 'invalid', 'rejected', 'failed', 'held'
  ));

-- A re-issue is a new document for the same invoice: a new uuid, a new position in the device
-- chain, and referenceOldUUID naming the document it replaces. So one invoice may now have more
-- than one receipt row - the original and its re-issues - and only the original has no reference.
-- One original receipt per invoice was enforced twice over the branch's history: first as a
-- constraint, then (20261210000800_ereceipt_credit_notes) as a partial unique index so credit
-- notes could repeat the invoice id. A re-issue is a receipt row for the same invoice, so both
-- have to give way to a rule that excludes re-issues.
alter table ereceipt_queue drop constraint if exists uq_ereceipt_invoice;
drop index if exists uq_ereceipt_receipt_invoice;
create unique index if not exists ereceipt_queue_invoice_original_key
  on ereceipt_queue (invoice_id)
  where reference_old_uuid is null and document_type = 'receipt';

-- The poll reads rows the authority has not judged yet.
create index if not exists idx_ereceipt_queue_awaiting_verdict
  on ereceipt_queue (accepted_at)
  where status = 'accepted';
