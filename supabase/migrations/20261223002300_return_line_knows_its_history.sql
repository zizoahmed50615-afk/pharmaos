-- 20261223002300 — a return line says what it knew when it was written
--
-- WHY. The specification asks every return to record "the quantity returned previously and now".
-- return_items could not: the quantity already returned existed only as a computation —
-- `return_service._returned_qty` sums ReturnItem.quantity for the invoice line, and the cap on a
-- return is `sold - that sum`. That computation answers "how much is still returnable" correctly,
-- and the invoice row lock makes it safe when two tills take goods back at once. What it cannot
-- do is answer, from the return's own row, what the pharmacy knew when it accepted the goods. A
-- figure derived months later is the sum over TODAY'S rows: the set has grown since, so it is not
-- the number the person at the counter saw, and an inspection asking what was known then gets an
-- answer that was not knowable then.
--
-- WHAT THIS ADDS. Two columns on return_items, written by the service from the SAME sum the cap
-- reads, in the same transaction, so the stored pair cannot disagree with the refusal it came
-- from:
--
--   quantity_previous  the display-unit quantity already returned against this invoice line
--                      before this return — the number the cap subtracted;
--   quantity_now       the display-unit quantity this line returns.
--
-- Both are at the SOLD PACKAGING LEVEL, the same unit as return_items.quantity, and both are per
-- LINE: one return that takes back 2 sound and 1 damaged of a three-unit line writes two rows,
-- each recording previous = 0 (what the cap saw for that invoice line) and now = its own 2 or 1.
--
-- THE CAP DOES NOT READ THESE COLUMNS, AND MUST NOT. It keeps computing from the sum. A second
-- implementation of "how much is left" is how this tree produced three separate disagreements in
-- one day; this pair is the record of what the one implementation saw, not a rival to it. Nothing
-- refuses a return by looking at these columns.
--
-- EXISTING ROWS ARE NULL, NEVER GUESSED. A return recorded before this migration was never told
-- what had been returned before it, so the honest value is "not recorded" — and a number
-- reconstructed from today's rows would be a claim that the return knew something it was never
-- told, which is the exact defect the columns exist to prevent. No backfill, and no server
-- default: a writer that does not set the pair records nothing rather than a zero that reads as
-- "nothing had come back".

ALTER TABLE return_items
    ADD COLUMN IF NOT EXISTS quantity_previous NUMERIC(10, 3),
    ADD COLUMN IF NOT EXISTS quantity_now NUMERIC(10, 3);

COMMENT ON COLUMN return_items.quantity_previous IS
    'Display-unit quantity already returned against this invoice line when this return was '
    'written — the sum the over-return cap subtracted, stored as the cap saw it. NULL means the '
    'return predates the record (before 20261223002300), not that nothing had been returned.';

COMMENT ON COLUMN return_items.quantity_now IS
    'Display-unit quantity this return line takes back, the other half of the pair. NULL means '
    'the return predates the record (before 20261223002300).';

-- HALF A PAIR IS NOT A RECORD. A writer that sets one column and not the other produces a row
-- that cannot be read as either statement; the service always writes both, so this refuses only
-- the state that would be new information nobody can interpret. Both NULL stays allowed: that is
-- every row written before this migration.
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS ck_return_item_history_complete;
ALTER TABLE return_items
    ADD CONSTRAINT ck_return_item_history_complete CHECK (
        (quantity_previous IS NULL) = (quantity_now IS NULL)
    );
