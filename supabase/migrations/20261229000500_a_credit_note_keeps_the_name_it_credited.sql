-- 20261229000500 — a credit note names the line as the SALE named it, not as the catalogue does now
--
-- invoices.invoice_items.sold_name was frozen when the sale was written (20261223000800), so a
-- rename cannot rewrite a receipt already made. The credit note was not: return_items carried no
-- name, so build_credit_note_payload read medications.trade_name_ar at the moment the document was
-- BUILT. That moment is not the moment of the return - a note whose original receipt has not been
-- judged valid is held and built later, possibly days later - so a medicine renamed in between
-- produced a credit note that named a product the customer never bought, against a sale whose own
-- receipt names the old one. The two documents disagree about the same goods.
--
-- It also breaks the chain. The credit note's eta_uuid is the hash of its canonical bytes, so the
-- same return built before and after a rename is two different documents with two different uuids.
--
-- sold_name is copied from the sale line the return credits. NULL is kept for a return whose sale
-- line predates the column and whose medication row could not name it: the payload then falls back
-- to the live name, which is the old behaviour, and is recorded here rather than guessed.

ALTER TABLE return_items
    ADD COLUMN IF NOT EXISTS sold_name VARCHAR(255);

-- The sale line is the authority: it is what the customer was given.
UPDATE return_items ri
SET sold_name = ii.sold_name
FROM invoice_items ii
WHERE ii.id = ri.invoice_item_id
  AND ri.sold_name IS NULL
  AND ii.sold_name IS NOT NULL;

-- A return with no sale line (an oversold line came from no batch, but it still has one; this is
-- the row written before invoice_item_id was filled) falls back to the medication's current name,
-- which is exactly what the payload was reading before this migration.
UPDATE return_items ri
SET sold_name = COALESCE(m.trade_name_ar, m.trade_name)
FROM medications m
WHERE m.id = ri.medication_id
  AND ri.sold_name IS NULL;
