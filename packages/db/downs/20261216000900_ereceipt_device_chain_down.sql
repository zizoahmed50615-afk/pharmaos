-- 20261216000900_ereceipt_device_chain_down.sql
-- Remove the per-device chain: the unique index first, then the columns it and the
-- states were built on. Nothing is deleted - dropping a column drops the values it
-- held, and this file says so rather than pretending the chain is recoverable.
--
-- The reverse-order runner reaches this file last of the three e-receipt migrations,
-- so by the time it runs, 20261216001000 has already restored the tills foreign key
-- and 20261216001100 has removed the held state.
DROP INDEX IF EXISTS ereceipt_queue_device_sequence_key;
ALTER TABLE ereceipt_queue
    DROP COLUMN IF EXISTS invalid_reasons,
    DROP COLUMN IF EXISTS validated_at,
    DROP COLUMN IF EXISTS reference_old_uuid,
    DROP COLUMN IF EXISTS previous_uuid,
    DROP COLUMN IF EXISTS device_sequence,
    DROP COLUMN IF EXISTS device_id;
