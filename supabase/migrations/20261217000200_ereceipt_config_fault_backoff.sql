-- A credential fault is a human problem, so the row keeps retrying and stays visible - but it must
-- not retry at drain cadence. A wrong pre-shared key sent to ETA's identity service every 15
-- minutes is a machine hammering a government endpoint with bad credentials, which is how an
-- account or an IP gets throttled or flagged, and the resulting outage looks like something other
-- than the mistake it is.
--
-- So the config-fault class gets its own schedule: the row counts its config faults and carries the
-- time of its next attempt, growing from about a minute to about an hour and then staying there.
-- The credential is device-wide, so one fixed key makes every waiting row eligible again at once.
--
-- Separate from submission_attempts on purpose: that counter answers "how many times have we tried
-- to submit this document" and caps at 8; this one answers "how often did the device fail to
-- authenticate". A credential fault is not the document's fault and must not spend the document's
-- eight attempts, or a week of a wrong key would park a receipt that was never even looked at.
alter table ereceipt_queue
  add column if not exists config_fault_attempts integer NOT NULL DEFAULT 0,
  add column if not exists next_attempt_at timestamptz;

comment on column ereceipt_queue.config_fault_attempts is
  'Consecutive attempts that failed to authenticate at all (EtaConfigError). Reset to 0 as soon as a call gets past the token endpoint, and when eta-provision writes new credentials.';
comment on column ereceipt_queue.next_attempt_at is
  'Earliest time the drain may try this row again. NULL means now. Set only by the config-fault class; every other outcome leaves it NULL so the drain behaves exactly as before.';

-- The drain skips rows that are waiting out a backoff; this index keeps that filter cheap.
create index if not exists idx_ereceipt_queue_next_attempt
  on ereceipt_queue (next_attempt_at)
  where next_attempt_at is not null;
