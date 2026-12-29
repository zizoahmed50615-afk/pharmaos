-- The e-receipt outbox stores the exact document whose hash it issued as the uuid.
--
-- The first cut stored the pre-document payload in the JSONB column and rebuilt the document at
-- send with the same builder. The builder is deterministic, so the bytes should have matched, and
-- the send-time check said they did not: `jsonb` does not preserve key order, and ETA's canonical
-- form is a concatenation in the document's own property order, so a payload that made a round
-- trip through jsonb canonicalizes to a different string. The receipt would then be submitted with
-- a uuid that is not the hash of the bytes submitted, which the authority rejects as tampered.
--
-- json text preserves insertion order, and `eta_canonical.load_json` parses with the order kept.
-- So the document that was hashed at issue is stored as text and re-read at send, and `payload`
-- stays JSONB for the screens and reports that read it as data rather than as bytes.
alter table ereceipt_queue
  add column if not exists document_json text;

comment on column ereceipt_queue.document_json is
  'The receipt document exactly as hashed when its uuid was issued, as JSON text (order preserved). The worker submits this, not a rebuild: jsonb does not preserve property order and the canonical form depends on it.';

-- A credit note may be queued before the receipt it refers to has been judged valid. The
-- authority's 202 means accepted-for-processing, not valid: a receipt can be accepted and then
-- invalidated, so a return that references it points at something ETA does not consider a
-- receipt. The row is held instead, with the reason written beside it, and the drain promotes it
-- once the original is valid. Held is not failed: nothing was attempted.
alter table ereceipt_queue
  add column if not exists held_reason text;

-- 'held' joins the status set: a document that is waiting on a condition is neither pending nor
-- failed, and the drain must be able to see it in order to promote it. The original constraint
-- named the eight states the outbox had before the return hold existed.
alter table ereceipt_queue drop constraint if exists chk_ereceipt_status;
alter table ereceipt_queue
  add constraint chk_ereceipt_status CHECK (status IN (
    'pending', 'building', 'signed', 'submitting',
    'submitted', 'accepted', 'rejected', 'failed', 'held'
  ));
