-- 20261218000900_batch_held_uncoupled.sql
--
-- Once a sale may exceed recorded stock, quantity is a book figure and held_quantity
-- is a physical fact. A constraint that ties a fact to an estimate keeps rejecting
-- true states: a lot at quantity 0 with one returned unit awaiting inspection is a
-- normal day, and held <= GREATEST(quantity, 0) forbids it.
--
-- damaged_quantity <= held_quantity STAYS: that is the clause that protects the
-- shelf, because a damaged unit must never be counted as good.
ALTER TABLE medication_batches
    DROP CONSTRAINT IF EXISTS chk_medication_batches_held;
ALTER TABLE medication_batches
    ADD CONSTRAINT chk_medication_batches_held
    CHECK (
        held_quantity >= 0
        AND damaged_quantity >= 0
        AND damaged_quantity <= held_quantity
    );
COMMENT ON CONSTRAINT chk_medication_batches_held ON medication_batches IS
    'A hold is a physical fact and may exceed a signed or zero count. damaged <= held '
    'is the clause that matters: a damaged unit is never counted as sellable. '
    'Deliberately NOT coupled to quantity (2026-12-18).';
