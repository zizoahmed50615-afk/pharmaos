-- line_no: the position of a document's line, as the document was built.
--
-- NUMBERED 20261220000600 on 2026-12-20. It was 20991231000000 (a sentinel that sorted
-- last forever, so any later migration sorted before a change that had already been applied
-- on real databases). The DDL below is idempotent: it ran under the sentinel name in every
-- existing database, so re-applying it as a renumbered migration adds nothing and fails at
-- nothing.
--
-- The defect: invoice_items, return_items and purchase_items carried no position, so
-- the order of the lines on a printed receipt came from created_at - and a sale writes
-- all its lines in one transaction, where NOW() is the transaction's start time, so
-- every line shares the same timestamp to the microsecond. Ordering by created_at (or
-- by the random UUID id, which is what made it stable after 2026-12-18) gives an order
-- that repeats but is not the order the cashier rang the lines up in. The customer holds
-- that document, and a return that references a line by its place on the receipt
-- references a place that was never stored.
--
-- line_no is written by the sale from the cart order: lines in the order they were
-- added, and within one cart line the FEFO slices in the order the till picked them.
-- Both are facts the sale knows at the moment it writes them; neither is derived from an
-- id or from a timestamp.
--
-- THE BACKFILL IS DELIBERATELY EMPTY. For a row written before this column existed, the
-- only order recoverable is (created_at, id) - a stable order, and not the cart order.
-- Writing that into line_no would make every historical receipt CLAIM an order nobody
-- recorded, and a document that asserts a false order is worse than one that says it has
-- none. NULL means "this line's place was not recorded"; the read paths sort those rows
-- last, by (created_at, id), which is exactly what they did before.

ALTER TABLE invoice_items ADD COLUMN IF NOT EXISTS line_no INTEGER;
ALTER TABLE return_items ADD COLUMN IF NOT EXISTS line_no INTEGER;
ALTER TABLE purchase_items ADD COLUMN IF NOT EXISTS line_no INTEGER;

-- A position is 1 or more. NULL is the "not recorded" above, not a zero.
ALTER TABLE invoice_items DROP CONSTRAINT IF EXISTS invoice_items_line_no_positive;
ALTER TABLE invoice_items ADD CONSTRAINT invoice_items_line_no_positive
    CHECK (line_no IS NULL OR line_no >= 1);
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS return_items_line_no_positive;
ALTER TABLE return_items ADD CONSTRAINT return_items_line_no_positive
    CHECK (line_no IS NULL OR line_no >= 1);
ALTER TABLE purchase_items DROP CONSTRAINT IF EXISTS purchase_items_line_no_positive;
ALTER TABLE purchase_items ADD CONSTRAINT purchase_items_line_no_positive
    CHECK (line_no IS NULL OR line_no >= 1);

COMMENT ON COLUMN invoice_items.line_no IS
    'The line''s place in the sale, from the cart order. NULL on rows written before it existed: the order was never recorded, so it is not guessed.';
COMMENT ON COLUMN return_items.line_no IS
    'The line''s place in the credit note, from the order the return was rung up. NULL on older rows.';
COMMENT ON COLUMN purchase_items.line_no IS
    'The line''s place in the purchase order, from the order the order was written. NULL on older rows.';
