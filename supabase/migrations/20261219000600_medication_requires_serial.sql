-- 20261219000600_medication_requires_serial.sql
--
-- WHETHER A MEDICINE REQUIRES A SERIAL IS A FACT ABOUT THE MEDICINE, AND NOBODY HAS
-- RECORDED IT. `serials` exists on the receive and dispense payloads as what was
-- CAPTURED, so the product can show a serial once one arrives and cannot tell "this
-- line needed one and has none" from "this line never needed one". The EDA dispense
-- report is about controlled substances, and the controlled ones are the ones that
-- carry a serial: without this column the report cannot identify a controlled
-- dispense from the product's own data.
--
-- THREE VALUES, NOT A BOOLEAN. A boolean would have to answer the question the serial
-- check depends on - may this be sold without a serial - and "nobody has said" is not
-- "no". Every row that exists before this column did is 'unknown', and unknown must
-- never be read as not_required: that default is what decides whether a controlled
-- sale is allowed to complete.

ALTER TABLE medications
    ADD COLUMN requires_serial VARCHAR(16) NOT NULL DEFAULT 'unknown';

ALTER TABLE medications
    ADD CONSTRAINT chk_medications_requires_serial
    CHECK (requires_serial IN ('required', 'not_required', 'unknown'));

COMMENT ON COLUMN medications.requires_serial IS
    'required / not_required / unknown. unknown is not "no": a sale of a medicine whose '
    'serial requirement is unknown is not treated as a medicine that needs no serial.';
