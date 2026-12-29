-- The e-receipt outbox gains the chain ETA requires, and the states that separate
-- "submitted" from "accepted by the authority".
--
-- ETA's receipt v1.2 makes header.uuid mandatory on the way in: a 64-character hex
-- SHA-256 the taxpayer computes from the receipt with its own uuid emptied. header.previousUUID
-- is mandatory too, and the empty string is accepted only for the first receipt a POS device
-- ever issues. So the id has to exist when the sale is issued, not when the worker sends it,
-- and the chain needs a device identity and a per-device sequence to be meaningful with two
-- tills interleaving.
--
-- device_id is the till the sale came from (tills.id, reached through cash_sessions.till_id).
-- It is nullable because both of those links are nullable today: a session opened by a client
-- the gateway could not place has no till. A row without a device cannot be chained, and the
-- enqueue path refuses rather than issuing an unchained receipt - see the service.
alter table ereceipt_queue
  add column if not exists device_id uuid references tills (id),
  add column if not exists device_sequence bigint,
  add column if not exists previous_uuid text,
  -- A re-issue of an Invalid receipt carries the uuid it replaces. NULL for a first issue.
  add column if not exists reference_old_uuid text,
  -- accepted means submitted; only validated means the authority judged it acceptable.
  add column if not exists validated_at timestamptz,
  -- Per-field reasons from Get Receipt Details when the authority marks a receipt Invalid.
  add column if not exists invalid_reasons jsonb;

-- One sequence per device, and no two receipts may claim the same slot. The partial index
-- leaves legacy rows alone: they have no device and therefore no place in any chain.
create unique index if not exists ereceipt_queue_device_sequence_key
  on ereceipt_queue (device_id, device_sequence)
  where device_id is not null;

comment on column ereceipt_queue.device_id is
  'The till that issued the receipt (tills.id). The chain is per device: ETA accepts an empty previousUUID only for the first receipt that device ever issues.';
comment on column ereceipt_queue.device_sequence is
  'Position of this receipt in its device chain, allocated in the same transaction as the sale.';
comment on column ereceipt_queue.previous_uuid is
  'The uuid of the previous receipt from the same device, empty string only for the first.';
