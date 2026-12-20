-- 20261218000600_stock_movement_writeoff_cause.sql
--
-- Why stock was written off, as a FIELD rather than a prefix in the reason.
--
-- 20261218000300 (purchase returns) and the damaged-return rule both destroy stock,
-- and until now the only thing that told an expired write-off from a damaged one was
-- free text: the movement's `reason` began 'damaged_writeoff:' if whoever wrote the
-- caller remembered. A convention in free text is violated by the first person who
-- types a reason without knowing it exists, which is every person who was not in the
-- conversation that invented it.
--
-- So the cause gets a column, constrained to the movement type that has a cause and to
-- the two values that mean anything. The reason stays free text for the sentence a
-- human writes ("destroyed at the counter, witnessed by the pharmacist"); the cause is
-- what a report groups by, and it cannot be typed over.

ALTER TABLE stock_movements
    ADD COLUMN IF NOT EXISTS writeoff_cause VARCHAR(20);

ALTER TABLE stock_movements
    DROP CONSTRAINT IF EXISTS chk_stock_movements_writeoff_cause;

ALTER TABLE stock_movements
    ADD CONSTRAINT chk_stock_movements_writeoff_cause CHECK (
        writeoff_cause IS NULL
        OR (movement_type = 'expiry_writeoff' AND writeoff_cause IN ('expired', 'damaged'))
    );

COMMENT ON COLUMN stock_movements.writeoff_cause IS
    'expired | damaged, on expiry_writeoff movements only (20261218000600). The report '
    'groups by this; `reason` is the sentence a person wrote and is never parsed.';
