-- 20261217001000_batch_held_quantity.sql
-- A returned unit goes back to the lot it was sold from, and "not sellable until
-- somebody looks at it" becomes a quantity on that lot instead of a second row.
--
-- The defect this replaces: a return created a NEW batch row carrying the same
-- batch_number, the expiry and the returned quantity, status 'quarantined'. A sale
-- of 2 units took LOT-2026-A1 from 5000 to 4996, and two 1-unit refunds left that
-- lot at 4996 with two more rows beside it holding 1 unit each - one physical lot
-- as three rows, after two refunds. A pharmacy that takes returns all day gets a
-- row per returned unit and loses the lot traceability batch numbers exist for.
--
-- Crediting the lot it was sold from is the fix, but it needs a place to say "these
-- units are physically here and must not be sold yet". Batch status cannot say it:
-- 'quarantined' on the row would lock the 4996 sellable units too. A separate row
-- cannot say it either, which is the defect. So the lot keeps one row and the
-- returned-but-uninspected units are held ON it:
--
--     sellable = quantity - held_quantity   (active batches)
--
-- held_quantity is never physical stock of its own: it is a slice of quantity that
-- the derived cache (branch_inventory.cached_quantity) does not count and FEFO does
-- not sell. The CHECK keeps the two honest - a hold larger than the lot, or a
-- negative one, is not a state the product can describe.
--
-- READ THIS BEFORE SUMMING quantity IN A NEW REPORT. This column changed what
-- medication_batches.quantity means to a reader: it is PHYSICAL stock, held units
-- included. So every figure built on it answers one of two questions, and it has to
-- say which:
--
--   "what can I sell"  ->  SUM(quantity - held_quantity) over active, non-deleted,
--                          non-expired rows. This is what branch_inventory
--                          .cached_quantity holds, what FEFO slices, what
--                          /pos/search's available_quantity reports, and what the
--                          valuation report values. A figure titled sellable that
--                          counted held units would overstate the shelf.
--   "what is on my shelf" -> SUM(quantity). Correct for a physical count (a
--                          stocktake must count what is in the lot), for expiry and
--                          near-expiry alerts (it is here and it will expire), and
--                          for the inventory value of stock on hand.
--
-- batch_status_report answers both on purpose: each status bucket carries
-- total_quantity (physical) beside held_quantity and held_value, and sellable_value
-- subtracts the held value. One number never stands for two questions there, and a
-- new report that needs both should follow the same shape rather than pick one.

ALTER TABLE medication_batches
    ADD COLUMN held_quantity DECIMAL(12,3) NOT NULL DEFAULT 0;

ALTER TABLE medication_batches
    ADD CONSTRAINT chk_medication_batches_held
    CHECK (held_quantity >= 0 AND held_quantity <= quantity);

-- The pending-inspection list ("what came back today and has not been looked at")
-- reads only rows with a hold, which is a small slice of a branch's batches.
CREATE INDEX idx_batches_held
    ON medication_batches (branch_id, medication_id)
    WHERE held_quantity > 0 AND NOT is_deleted;

COMMENT ON COLUMN medication_batches.held_quantity IS
    'Units inside this batch that are physically present but not sellable until '
    'released (customer returns pending pharmacist inspection). sellable = '
    'quantity - held_quantity; the derived cache and FEFO both exclude held units.';
