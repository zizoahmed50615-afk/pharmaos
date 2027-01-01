-- THE BACKFILL, NARROWED TO WHERE IT IS PROVABLE, AND A VIEW THAT COUNTS WHAT IT COULD NOT PRICE.
--
-- The row this serves wanted the cost derived from the frozen invoice line. That line is not reachable from a
-- movement: purchase_receipt_lines carries the frozen cost (unit_cost, cost_per_smallest_unit) but NO batch
-- id, and inventory_service.receive_batch writes the movement with reference_type='purchase_order' and
-- reference_id=<purchase order id>. So the only path from a movement to a priced receipt is through the batch
-- the movement names - and a batch's purchase_price is exact only when the batch and the movement are the
-- SAME receipt event.
--
-- WHERE THAT IS PROVABLE, and nowhere else:
--   * the movement created the batch: movement_type='purchase_in', reference_type='purchase_order', and it is
--     the only purchase_in movement on that batch (receive_batch creates one batch per receipt, so a second
--     purchase_in on the same batch is a different event and the batch's single price cannot speak for both);
--   * the batch carries a price at all.
-- Everything else stays NULL. A later sale, an adjustment, an expiry writeoff, an opening balance with no
-- invoice: each keeps NULL and is COUNTED BY REASON in stock_movement_cost_coverage below, because a NULL that
-- is reported is honest and a number that was guessed is a lie that survives every future reconciliation.
--
-- No default, no zero, no average, no proximity join. If the exact set turns out to be small, that is a
-- finding about the schema and it belongs in the report rather than behind a wider join.
-- THE RULE IS A FUNCTION, NOT A ONE-OFF STATEMENT. The migration calls it once to backfill, and the test that
-- proves both directions calls the SAME definition after seeding - a test that restated the rule in its own
-- SQL would agree with itself and not with the product.
CREATE OR REPLACE FUNCTION backfill_stock_movement_unit_cost() RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
  written integer;
BEGIN
  UPDATE stock_movements m
  SET unit_cost = b.purchase_price
  FROM medication_batches b
  WHERE m.batch_id = b.id
    AND m.unit_cost IS NULL
    AND m.movement_type = 'purchase_in'
    AND m.reference_type = 'purchase_order'
    AND b.purchase_price IS NOT NULL
    AND (
      SELECT count(*) FROM stock_movements m2
      WHERE m2.batch_id = m.batch_id AND m2.movement_type = 'purchase_in' AND NOT m2.is_deleted
    ) = 1;
  GET DIAGNOSTICS written = ROW_COUNT;
  RETURN written;
END;
$$;

COMMENT ON FUNCTION backfill_stock_movement_unit_cost() IS
  'Writes unit_cost on the movements whose cost is provable: the purchase_in movement that created a batch, '
  'from a purchase order, where it is the only purchase_in on that batch. Every other movement keeps NULL. '
  'Returns the number of rows written.';

SELECT backfill_stock_movement_unit_cost();

-- WHAT THE LEDGER CAN AND CANNOT PRICE, BY REASON. This is the report the row asks for: every movement is in
-- exactly one row of it, so the priced set and the unpriced remainder are both visible and neither can shrink
-- silently. The reason column is the movement's own type, because that is what the tree records; it is not a
-- sentence written by a report about itself.
CREATE OR REPLACE VIEW stock_movement_cost_coverage AS
SELECT
  m.movement_type AS reason,
  count(*) AS movements,
  count(*) FILTER (WHERE m.unit_cost IS NOT NULL) AS with_cost,
  count(*) FILTER (WHERE m.unit_cost IS NULL) AS without_cost
FROM stock_movements m
WHERE NOT m.is_deleted
GROUP BY m.movement_type;

COMMENT ON VIEW stock_movement_cost_coverage IS
  'Every stock movement, counted once, by its own type, split into those carrying a unit_cost and those that '
  'do not. A movement without a cost is not an error: it is a movement whose value could not be derived from '
  'a priced source, and this view is where that remainder is counted rather than defaulted.';
