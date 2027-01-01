-- THE MOVEMENT CARRIES WHAT THE UNITS COST WHEN THE VALUE MOVED.
--
-- Why this table. `stock_movements` is append-only and idempotent (models/operations.py: "the movement IS
-- the effect, and this table is append-only, so a key written here cannot be rewritten"), so a cost written
-- here at the moment of the movement is written once and cannot be revised afterwards - which is exactly
-- what a value ledger needs and what `medication_batches.purchase_price` cannot give, because that is a
-- single current column with no history.
--
-- What it is for. The inventory reconciliation (pair 4: 1120 + 1121 + 1122 equals the stock ledger's value)
-- cannot be computed while a movement has no cost. Until it exists, every rule that moves inventory value -
-- P5, P6a/b/c, P7, P8, P16, P17, P18, P19 - is unchecked by any gate.
--
-- NULL IS A STATE, NOT A ZERO. A movement whose cost cannot be derived from a priced source keeps NULL and
-- is reported by reason (an expiry writeoff, a stocktake adjustment, an opening balance with no invoice). A
-- NULL that is reported is honest; a number that was guessed is a lie that survives every future
-- reconciliation. So the column has no default and no backfill value invented for it.
--
-- The backfill is NOT in this migration, and that is deliberate: the priced source has to be established
-- before a number is written into money rows. See the note in the branch's report - `purchase_receipt_lines`
-- carries the frozen cost per smallest unit but no batch id, so a movement cannot be joined to the invoice
-- line that priced it by any key the tree has.
ALTER TABLE stock_movements
  ADD COLUMN IF NOT EXISTS unit_cost numeric(14, 4);

COMMENT ON COLUMN stock_movements.unit_cost IS
  'Cost of one smallest unit at the moment this movement moved value, in the movement''s own currency. '
  'Written once and never revised, because this table is append-only. NULL means no priced source was '
  'available for this movement - it is reported by reason rather than defaulted, zeroed or averaged.';
