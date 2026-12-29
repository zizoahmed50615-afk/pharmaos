-- THE STATUS WORD EXISTED IN FOUR PLACES AND NOTHING MADE THEM AGREE.
--
-- licensing/runtime.py's constants, the ORM model's CheckConstraint, the migration that owns this
-- table's CHECK, and the chain's closed event Literal. On 25 Dec 2026 a migration re-added the
-- CHECK with the values it happened to find, `revoked` was not among them, and the symptom was ten
-- red tests in suites about revocation: the row was refused by the database, the evaluation caught
-- the IntegrityError and answered `error`, and every test asserting a status read `error` instead.
-- Nothing in the failure said "constraint".
--
-- The model and this file are now generated from STATUS_VOCABULARY, and
-- tests/licensing/test_the_status_vocabulary_is_one_list.py builds a scratch database the way the
-- licensing suite does, reads this constraint back, and fails if it disagrees with the code.
--
-- The list also gains 'clock_key_unavailable', which the runtime has been able to answer since the
-- keyring work and which no migration ever taught this table: a device in that state could not
-- persist it.
ALTER TABLE license_state
    DROP CONSTRAINT chk_license_state_status;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_state_status CHECK (status IN (
        'unlicensed', 'active', 'grace', 'read_only', 'revoked', 'clock_error', 'key_lost', 'error', 'tamper', 'clock_key_unavailable'));
