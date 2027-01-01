-- A BATCH SAYS WHERE ITS COST CAME FROM, BECAUSE THE PRICE ALONE CANNOT SAY IT.
--
-- `medication_batches.purchase_price` is NOT NULL and nothing in it distinguishes "this lot cost
-- 0.00" from "nobody ever entered a cost and the field was filled with a zero to get the lot onto
-- the shelf". Both arrive from the same door: an opening balance with no invoice, a delivery booked
-- before the invoice came, a free or bonus line. Every reader that multiplies by that column - the
-- opening stock value, the P&L's stock loss, the inventory reconciliation - has been reading the
-- second as if it were the first, which is why a write-off on such a lot reported a loss of exactly
-- 0.00 and nothing else.
--
-- THE FIX IS A SEPARATE FACT, NOT A CHANGE TO A MONEY COLUMN. Making purchase_price nullable would
-- make NULL spread into every query that reads it, before a launch, for a value most of them treat
-- as a number. This column is additive: no existing reader changes, and the ones that need to know
-- can now ask.
--
--   invoice  the price came from a supplier invoice or purchase order line
--   manual   a person entered it - a receive screen, an import file, a correction
--   unknown  nobody recorded where it came from; the price may be a real zero or a placeholder
--
-- EVERY EXISTING ROW IS 'unknown', ALL OF THEM, NOT ONLY THE ZERO-PRICED ONES. The tree does not
-- record which historical prices were typed from an invoice and which by hand, and inferring it
-- from the value would be inventing the answer this column exists to state. A row whose price is
-- 7.50 and whose provenance is unrecorded is 'unknown' in exactly the same way as one priced 0.00.
ALTER TABLE medication_batches
  ADD COLUMN IF NOT EXISTS cost_source varchar(10) NOT NULL DEFAULT 'unknown';

ALTER TABLE medication_batches
  DROP CONSTRAINT IF EXISTS chk_batches_cost_source;

ALTER TABLE medication_batches
  ADD CONSTRAINT chk_batches_cost_source
  CHECK (cost_source IN ('invoice', 'manual', 'unknown'));

COMMENT ON COLUMN medication_batches.cost_source IS
  'Where purchase_price came from: invoice (a supplier invoice or purchase order line), manual (a '
  'person entered it - receive screen, import file, correction), unknown (nobody recorded it; the '
  'price may be a real zero or a placeholder). Rows that predate this column are all unknown: the '
  'tree does not record which of them came from an invoice, and a guess from the value would be a '
  'claim about provenance that nobody made.';
