-- Manual inverse of 20261227000100_opening_stock_is_not_a_purchase.sql.
--
-- THIS DOWN CANNOT DELETE THE ROWS AND DOES NOT PRETEND TO. The first version deleted every
-- `opening_in` row before narrowing the constraint. Two things were wrong with it: on a pharmacy
-- that has been trading that deletes the movement history explaining where its stock came from
-- while the batches stay, and `stock_movements` refuses DELETE outright (20261212001200) - the
-- statement would have raised "financial rows are append-only" rather than running.
--
-- So the down has exactly one honest behaviour: narrow the constraint when no row carries the
-- value, and refuse when one does, naming why. Stock that has moved is not a rollback problem, it
-- is an inventory adjustment, and it belongs in the stocktake path with a reason and a name
-- against it.
DO $$
DECLARE
    existing integer;
    consumed integer;
BEGIN
    SELECT count(*) INTO existing FROM stock_movements WHERE movement_type = 'opening_in';

    IF existing > 0 THEN
        -- How many of those batches have since been sold, adjusted, transferred, written off or
        -- had a status change? Reported separately because the operator's next step differs: an
        -- untouched batch could be reversed by the import's own reversal, a consumed one cannot.
        SELECT count(DISTINCT m.batch_id)
          INTO consumed
          FROM stock_movements m
          JOIN medication_batches b ON b.id = m.batch_id
         WHERE m.movement_type = 'opening_in'
           AND m.is_deleted = false
           AND (
                b.status <> 'active'
             OR b.is_deleted = true
             OR b.quantity <> m.quantity_delta
             OR EXISTS (
                    SELECT 1 FROM stock_movements other
                     WHERE other.batch_id = m.batch_id
                       AND other.id <> m.id
                       AND other.is_deleted = false
                )
           );

        RAISE EXCEPTION
            'refusing to narrow chk_movement_type: % opening_in movement(s) exist, % of their batches have been consumed or changed since. This down cannot remove them - stock_movements is append-only - so the only ways forward are to keep the value or to reverse those imports through the product''s reversal path.',
            existing, consumed
            USING ERRCODE = 'raise_exception';
    END IF;
END $$;

ALTER TABLE stock_movements DROP CONSTRAINT IF EXISTS chk_movement_type;
ALTER TABLE stock_movements
    ADD CONSTRAINT chk_movement_type CHECK (
        movement_type IN (
            'purchase_in', 'sale_out', 'return_in', 'return_out',
            'adjustment', 'quarantine', 'expiry_writeoff', 'transfer_in', 'transfer_out',
            'sale_cancelled'
        )
    );
