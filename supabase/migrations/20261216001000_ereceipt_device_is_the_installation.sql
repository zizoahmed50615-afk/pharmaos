-- The device in the receipt chain is the INSTALLATION, not the till.
--
-- 20261216000900 put device_id on ereceipt_queue as a foreign key to tills. That was wrong,
-- and the tree said so on the first test run: a sale with no cash session is normal here
-- (test_cashier_m10 asserts cash_session_id IS NULL as a valid case), so a till is a business
-- concept - which drawer, which shift, which cashier - and an optional one. It is not the
-- device.
--
-- The device is the machine running PharmaOS, which is always known because it is the machine
-- the code is executing on, and it is already an identity in this product: the licence is bound
-- to the hardware fingerprint (licensing/hwid.py, 32 characters, the board serial corroborated by
-- the processor), and ETA's own credential list carries a serial per device rather than per till.
-- So device_id becomes that fingerprint: a string, with no foreign key to anything.
alter table ereceipt_queue
  drop constraint if exists ereceipt_queue_device_id_fkey;

alter table ereceipt_queue
  alter column device_id type text using device_id::text;

comment on column ereceipt_queue.device_id is
  'The installation that issued the receipt: the licence hardware fingerprint (licensing/hwid.py). The chain is per installation, which is what the authority means by a POS device.';
