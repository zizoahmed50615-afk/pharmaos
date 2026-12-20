-- Reverse of 20261218000900_batch_held_uncoupled: restores the coupled CHECK, which held
-- damaged_quantity inside held_quantity.
ALTER TABLE medication_batches DROP CONSTRAINT IF EXISTS chk_medication_batches_held;
ALTER TABLE medication_batches
    ADD CONSTRAINT chk_medication_batches_held
    CHECK (
        held_quantity >= 0
        AND damaged_quantity >= 0
        AND damaged_quantity <= held_quantity
    );
