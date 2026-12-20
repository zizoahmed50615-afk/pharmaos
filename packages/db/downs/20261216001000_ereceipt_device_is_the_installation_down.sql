-- 20261216001000_ereceipt_device_is_the_installation_down.sql
-- Put device_id back to a till reference, which is the shape 20261216000900 gave it.
--
-- The cast back to uuid REFUSES on any row that holds a hardware fingerprint, because
-- a fingerprint is not a uuid. That refusal is the point: the column was changed
-- because a till cannot identify an installation, and a database that has recorded
-- installations cannot be described by the old shape without discarding them. On the
-- from-zero run the table is empty and the cast is a no-op.
ALTER TABLE ereceipt_queue
    DROP CONSTRAINT IF EXISTS ereceipt_queue_device_id_fkey;

ALTER TABLE ereceipt_queue
    ALTER COLUMN device_id TYPE uuid USING device_id::uuid;

ALTER TABLE ereceipt_queue
    ADD CONSTRAINT ereceipt_queue_device_id_fkey
    FOREIGN KEY (device_id) REFERENCES tills (id);
