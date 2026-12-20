-- Reverse of 20261219000600_medication_requires_serial.
ALTER TABLE medications DROP CONSTRAINT IF EXISTS chk_medications_requires_serial;
ALTER TABLE medications DROP COLUMN IF EXISTS requires_serial;
