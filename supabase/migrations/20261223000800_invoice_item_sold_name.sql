-- 20261223000800 — a sale line keeps the name it was sold under
--
-- ID: 20261223000300 is taken (customer lane's permission codes), so this migration
-- takes the next free slot before the returns work at 000600. It was cut as 000300 and
-- renumbered on 2026-12-23 because the number was never applied anywhere but a lane's
-- scratch database.
--
-- ONE COLUMN, ONE ANSWER: `invoice_items.sold_name` is the single record of "what was
-- this line sold as". The sales write path owns it, the receipt prints it, and every
-- other phase reads it. There is deliberately no second column for the same fact under
-- another name (the customers lane had one planned and now reads this one).
--
-- The receipt printed `medications.trade_name_ar or trade_name` read at PRINT time,
-- not at sale time. So a medicine renamed in the catalogue (a corrected Arabic
-- name, a supplier's spelling fixed, a product merged into another) rewrote the
-- paper of every sale already made: reprinting a month-old receipt produced a name
-- the customer never saw, and a sales page that joined the catalogue showed the
-- current name against a historical sale.
--
-- A name is a historical fact of the sale the same way the price and the unit cost
-- already are (20260711000500 keeps the prices, 20261207000100 keeps the cost). This
-- column is that fact: the name the line was rung up under.
--
-- WHY THE SAME EXPRESSION THE PAPER USED: the backfill copies exactly what the
-- receipt showed at read time - `trade_name_ar` when the catalogue has an Arabic
-- name, otherwise `trade_name` - so no existing document starts printing something
-- it never printed. It is the best available truth for a row written before this
-- column existed, and it is stated here rather than left to a reader to guess.
--
-- NULL is possible only for a row the backfill could not name (the medication row is
-- gone, which the foreign key should prevent). The column is therefore made NOT NULL
-- only when nothing is left unnamed, and the rows that blocked it are named in the
-- warning instead of failing a migration on a device that has been trading.

ALTER TABLE invoice_items ADD COLUMN IF NOT EXISTS sold_name VARCHAR(255);

-- The money-row update guard (20261212001700) freezes every column of an
-- invoice_items row except the ones it lists, and a backfill is exactly the case it
-- does not cover. Off for this one statement, on immediately after.
ALTER TABLE invoice_items DISABLE TRIGGER USER;
UPDATE invoice_items ii
   SET sold_name = COALESCE(NULLIF(btrim(m.trade_name_ar), ''), m.trade_name)
  FROM medications m
 WHERE m.id = ii.medication_id
   AND ii.sold_name IS NULL;
ALTER TABLE invoice_items ENABLE TRIGGER USER;

DO $$
DECLARE
    missing INTEGER;
    sample  TEXT;
BEGIN
    SELECT COUNT(*) INTO missing FROM invoice_items WHERE sold_name IS NULL;
    IF missing = 0 THEN
        ALTER TABLE invoice_items ALTER COLUMN sold_name SET NOT NULL;
    ELSE
        SELECT string_agg(id::text, ', ' ORDER BY created_at)
          INTO sample
          FROM (SELECT id, created_at FROM invoice_items WHERE sold_name IS NULL
                ORDER BY created_at LIMIT 20) s;
        RAISE WARNING
            'invoice_items.sold_name is still NULL on % row(s): %. Their medication row '
            'is missing, so no name can be recovered for them. The NOT NULL constraint was '
            'NOT added; resolve them and re-run this migration.', missing, sample;
    END IF;
END $$;

-- The sales list filters by product name, and it must read the SOLD name rather
-- than the catalogue's current one. A plain btree index is no use for a fragment
-- search; this one is for the exact-name lookups the reports will do next.
CREATE INDEX IF NOT EXISTS idx_invoice_items_sold_name ON invoice_items (sold_name);
