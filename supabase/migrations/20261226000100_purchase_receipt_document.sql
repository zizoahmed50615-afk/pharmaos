-- 20261226000100 — a delivery is a document: one row per goods-in, its own number, what was
-- accepted, what the driver refused, and the terms of that delivery.
--
-- THE GAP, IN THE WORDS OF THE PATCH THAT NAMED IT (20261225000100, header, "NOT THE RECEIPT
-- DOCUMENT EITHER"): "There is still no row that IS a delivery: a goods-in writes N batches,
-- updates N lines and posts one payable, and the only thing keyed to the request is
-- purchase_receipt_keys. So a delivery has no number of its own, no rejected quantity, no
-- delivery-note reference and nowhere to record what the driver refused."
--
-- WHY THAT IS A DOCUMENT AND NOT A COLUMN, stated once so a reader does not have to infer it:
--
--   1. A pharmacy argues with a distributor about a delivery. "You billed twelve, eight arrived,
--      two were crushed and your driver took them back" is an argument about ONE delivery. With
--      no row that is the delivery there is nothing to argue with: the order is a total, the
--      ledger is a total, and the batches are lots. None of them is the delivery.
--   2. What the driver refused has nowhere to go. The two answers the product had were both
--      wrong: receive the refused units anyway (stock that is not on the shelf, and a payable for
--      it), or receive them and adjust afterwards (a delivery that arrived complete and was then
--      corrected, which is a lie nobody can unpick later).
--   3. The supply terms (bonus, discount, freight) accumulated on the purchase line. That is exact
--      within one delivery and a BLEND across several: a line received twice with 5% and then 0%
--      carries one discount figure that was never quoted by anybody. One row per delivery lets
--      each be written once, with its own terms, and the line's figure is their sum rather than a
--      guess about which delivery a number came from.
--   4. A receipt number is what a pharmacist writes on the paper the driver hands over. That is a
--      fact a human uses at the counter and on the phone, not a system detail.
--
-- WHAT A RECEIPT IS. purchase_receipts: one row per goods-in, with
--   * receipt_number        RCP-YYYYMMDD-NNNN, allocated by services/numbering.py, unique per
--                           branch (uq_purchase_receipt_number) and matched to the pattern every
--                           other numbered document uses;
--   * delivery_note_ref     the reference printed on the driver's own paper. NULL means nobody
--                           wrote it down, which is a fact and not an empty string;
--   * received_on           the PHARMACY's day the goods arrived, not the host's date and not the
--                           transaction's timestamp (services/timeutil.pharmacy_today);
--   * received_by           the person who signed for them (the actor of the goods-in);
--   * supplier_id           the distributor, copied from the order so the receipt stands alone.
-- purchase_receipt_lines: one row per purchase line in that delivery, carrying what was accepted,
-- what was refused and why, at the ORDER's packaging level (the same level qty_received and
-- qty_ordered use), plus the money that delivery brought with it.
--
-- WHY THE NUMBER'S DAY IS received_on AND NOT "today". A receipt written on Monday for goods that
-- arrived on Sunday is dated Sunday on the paper, and a number that says Monday would be the
-- second thing on the document that disagrees with the first. numbering.next_number takes the day
-- as an argument for exactly this reason; the counter row it locks is per branch, kind and day, so
-- a backdated receipt cannot collide with today's.
--
-- WHAT WAS ACCEPTED IS NOT WHAT WAS ORDERED, and the columns say so. accepted_quantity is what
-- went on the shelf and what the pharmacy owes for; refused_quantity is what the driver took back;
-- qty_ordered is untouched. A refusal is a fact about the DELIVERY, not a correction to the order:
-- the pharmacy still wants those units, and closing the order short is the pharmacist's decision
-- (purchase_service.cancel already exists for it), not something a goods-in should do silently.
-- qty_received accumulates ACCEPTED units only, so chk_po_item_qty still means what it always did.
--
-- THE IDENTITY, WHICH IS THE WHOLE POINT: a purchase line's totals ARE the sum of its receipts.
--
--   purchase_items.qty_received    = SUM(purchase_receipt_lines.accepted_quantity)
--   purchase_items.bonus_quantity  = SUM(purchase_receipt_lines.bonus_quantity)
--   purchase_items.discount_amount = SUM(purchase_receipt_lines.discount_amount)
--   purchase_items.freight_amount  = SUM(purchase_receipt_lines.freight_amount)
--
-- It is enforced by a DEFERRED CONSTRAINT TRIGGER, not by a comment and not by the service: a
-- receipt line and the line's totals are written in one transaction and in either order, so the
-- check has to run at COMMIT. A direct SQL write that adds a receipt line without moving the
-- purchase line is refused, and so is a purchase line whose qty_received is edited by hand
-- (a support fix, a partial restore, a script) into a figure its receipts do not add up to. If the
-- identity does not hold, the document is decoration, so the database holds it rather than asking
-- the next reader to.
--
-- The batch identity is NOT in that trigger, deliberately: medication_batches.quantity is a
-- sellable quantity that sales decrement, so comparing it to a receipt at any later moment would
-- be comparing a ledger that has moved with a document that has not. What the service writes at
-- receipt - (accepted + bonus) x pack factor at the cost per sellable unit - is asserted in
-- tests/test_purchase_receipt_document.py against the batch itself.
--
-- THE TERMS MOVE ONTO THE RECEIPT LINE; THE PURCHASE LINE KEEPS THEIR SUM. This is the change
-- 20261225000100 said it would enable ("it would let these figures be written once instead of
-- accumulated"). bonus_quantity, discount_amount and freight_amount stay on purchase_items,
-- because reports, the below-cost guard and chk_po_item_discount_cap read them there and a
-- generated column cannot see another table. What changes is what they MEAN: they are no longer
-- the figures a request happened to carry, they are the sum of the delivery documents, and the
-- trigger above refuses a row where they are anything else. The money on the receipt line is the
-- output of services/purchase_cost_service.py for that one delivery - gross, discount, freight,
-- payable and the cost per sellable unit - so the cost of one delivery can be read without
-- re-deriving it from a blend.
--
-- THE BACKFILL: THE ACCUMULATED FIGURES ARE MIGRATED, AND EVERY RECONSTRUCTED RECEIPT SAYS SO.
-- A tree that has received stock has purchase_items rows whose totals no receipt adds up to, so
-- the identity would be false from the first row for ever, and every later edit of such a row
-- would fail the trigger. So each purchase order with anything received gets ONE reconstructed
-- receipt (is_backfilled = TRUE, received_by NULL, delivery_note_ref NULL, and a note that says
-- where the figures came from), and each of its received lines gets one receipt line carrying the
-- accumulated figures. What the reconstruction cannot know, it does not invent:
--   * an order received in three deliveries becomes ONE receipt, because the old path stored only
--     the sum - three receipts would be three claims about which delivery carried what;
--     THE IDENTITY STILL HOLDS EXACTLY AFTER THAT COLLAPSE, and it is worth being precise about
--     what is and is not lost. It holds exactly because it is a sum over receipt lines: one line
--     carrying the accumulated accepted quantity is a sum that adds up to the line's qty_received,
--     to the piastre, for every reconstructed row (the migration checks this itself at the end and
--     warns if any row is off). What is lost is per-delivery truth - which delivery brought the
--     bonus, which one carried the freight, what the driver refused and on what day - because the
--     old path never recorded it. The reconstruction is therefore exact in total and silent on the
--     split, and it says so on its own face (is_backfilled, and the note on the row);
--   * received_on is the day of the last write to the line (purchase_items.updated_at, read in the
--     database session's timezone, which is documented to be the device's), which is the best
--     evidence the tree holds and is not the day of the first delivery;
--   * received_by is NULL, because the old path recorded no receiver for a line;
--   * cost_per_smallest_unit is NULL. The price the old path actually wrote is in
--     medication_batches, and recomputing it here would state a figure this row cannot check. The
--     inputs to compute it (payable, accepted + bonus, pack_factor) are on the line, so a reader
--     who wants the figure can compute it and see it is a derivation rather than a record.
-- The alternative - leave history alone and let the identity hold only for receipts written from
-- now on - was rejected because the mismatch would then be permanent and un-clearable, and because
-- the purchase line's accumulated terms would have no document to be the sum of, which is the
-- exact defect this migration exists to remove.
--
-- NOT A PURCHASE RETURN AND NOT A CREDIT NOTE. A refusal is goods that never entered stock; a
-- return is goods that did and went back (20261218000300), with its own payable movement. They are
-- different documents and must not be collapsed into one.
--
-- NOT PER-DELIVERY TAX EITHER. purchase tax is still not modelled on a line (see the docstring of
-- services/purchase_cost_service.py), and inventing a tax figure on a receipt would make it
-- disagree with an invoice that carries VAT on its own total.

-- The counter table only knows the document kinds that existed when it was written, and a receipt
-- number is allocated from the same counter. Same shape as 20261222140000 did for transfers.
ALTER TABLE document_number_counters
    DROP CONSTRAINT document_number_counters_type_known;
ALTER TABLE document_number_counters
    ADD CONSTRAINT document_number_counters_type_known
    CHECK (doc_type IN ('invoice', 'return', 'purchase_order', 'prescription', 'transfer', 'purchase_receipt'));

CREATE TABLE IF NOT EXISTS purchase_receipts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    purchase_order_id   UUID NOT NULL REFERENCES purchase_orders(id),
    -- Copied from the order so the document stands alone: a receipt printed for a distributor
    -- carries the supplier, and reading it must not need the order to still exist.
    supplier_id         UUID REFERENCES suppliers(id),
    receipt_number      VARCHAR(30) NOT NULL,
    --: The reference on the driver's own paper. NULL = nobody wrote it down; never '' (a blank
    --: string is a reference that says nothing and would still print).
    delivery_note_ref   VARCHAR(60),
    --: The pharmacy's day the goods arrived (services/timeutil.pharmacy_today), not the host's.
    received_on         DATE NOT NULL,
    --: Who signed for the goods. NULL only on a reconstructed receipt (is_backfilled), where the
    --: old path recorded no receiver for the line.
    received_by         UUID REFERENCES users(id),
    --: Free text about the delivery itself, kept for the reconstruction's own provenance note.
    note                TEXT,
    --: TRUE on the one receipt this migration reconstructs per already-received order, so a
    --: reader can tell a document that was recorded from one that was rebuilt out of a sum.
    is_backfilled       BOOLEAN NOT NULL DEFAULT FALSE,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT uq_purchase_receipt_number UNIQUE (branch_id, receipt_number),
    CONSTRAINT chk_purchase_receipt_number CHECK (receipt_number ~ '^RCP-[0-9]{8}-[0-9]{4,}$'),
    CONSTRAINT chk_purchase_receipt_note_ref CHECK (
        delivery_note_ref IS NULL OR btrim(delivery_note_ref) <> ''
    ),
    --: A receipt somebody wrote has a receiver. A reconstruction does not pretend to.
    CONSTRAINT chk_purchase_receipt_receiver CHECK (is_backfilled OR received_by IS NOT NULL)
);

COMMENT ON TABLE purchase_receipts IS
    'One goods-in: the delivery itself, with its own number, its delivery-note reference, the '
    'pharmacy day it arrived and who received it. What was accepted and what was refused is on '
    'purchase_receipt_lines, and the purchase line''s totals are the sum of those lines '
    '(enforced by trg_purchase_receipt_line_totals).';

COMMENT ON COLUMN purchase_receipts.receipt_number IS
    'RCP-YYYYMMDD-NNNN, allocated per branch and per received_on day by services/numbering.py. '
    'This is the number a pharmacist writes on the driver''s paper, so it is unique per branch and '
    'it carries the day the goods arrived.';

COMMENT ON COLUMN purchase_receipts.is_backfilled IS
    'TRUE on a receipt 20261226000100 reconstructed from a purchase line that was received before '
    'receipts were documents. Its figures are the line''s accumulated totals, its receiver and '
    'delivery note are unknown, and it stands for the deliveries nobody recorded separately.';

CREATE INDEX IF NOT EXISTS idx_purchase_receipts_order
    ON purchase_receipts (purchase_order_id, received_on, receipt_number)
    WHERE NOT is_deleted;

-- The screen a pharmacist opens to argue about a delivery: this branch, newest first.
CREATE INDEX IF NOT EXISTS idx_purchase_receipts_branch_day
    ON purchase_receipts (branch_id, received_on DESC, receipt_number)
    WHERE NOT is_deleted;

CREATE INDEX IF NOT EXISTS idx_purchase_receipts_supplier
    ON purchase_receipts (supplier_id, received_on DESC)
    WHERE supplier_id IS NOT NULL AND NOT is_deleted;

CREATE TABLE IF NOT EXISTS purchase_receipt_lines (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    receipt_id              UUID NOT NULL REFERENCES purchase_receipts(id),
    purchase_item_id        UUID NOT NULL REFERENCES purchase_items(id),
    --: Units that went on the shelf, at the order line's packaging level. These are the units the
    --: pharmacy pays for, and they are what purchase_items.qty_received accumulates.
    accepted_quantity       NUMERIC(12, 3) NOT NULL,
    --: Free units supplied with them, at the same level. Sellable stock that is not money owed.
    bonus_quantity          NUMERIC(12, 3) NOT NULL DEFAULT 0,
    --: Units the driver took back: damaged, short, wrong product, expired. NOT stock, NOT owed.
    refused_quantity        NUMERIC(12, 3) NOT NULL DEFAULT 0,
    refusal_reason          VARCHAR(200),
    --: The line's price at this delivery, snapshotted: the receipt must not change meaning when
    --: somebody edits an order line, and an order line's unit_cost is frozen by the guard anyway.
    unit_cost               NUMERIC(14, 4) NOT NULL,
    --: Smallest units inside one unit of the order's packaging level, as this delivery was
    --: converted (catalog_service.smallest_unit_factor). NULL when nothing was accepted: a
    --: conversion factor for zero units is a number nobody needs and could be wrong.
    pack_factor             NUMERIC(12, 3),
    gross_amount            NUMERIC(12, 2) NOT NULL DEFAULT 0,
    discount_amount         NUMERIC(12, 2) NOT NULL DEFAULT 0,
    freight_amount          NUMERIC(12, 2) NOT NULL DEFAULT 0,
    --: gross - discount + freight, which is what the supplier will invoice for this delivery.
    payable_amount          NUMERIC(12, 2) NOT NULL DEFAULT 0,
    --: payable / ((accepted + bonus) x pack_factor): the batch price this delivery wrote. NULL on
    --: a reconstructed receipt (see the header) and on a line with nothing accepted.
    cost_per_smallest_unit  NUMERIC(14, 4),
    --: The lot this delivery created, when it created one.
    batch_id                UUID REFERENCES medication_batches(id),
    --: TRUE on the lines of a reconstructed receipt (see purchase_receipts.is_backfilled). It is
    --: on the line as well because the two figures this row cannot state honestly are per line,
    --: and a constraint cannot read the parent row.
    is_backfilled           BOOLEAN NOT NULL DEFAULT FALSE,

    is_deleted              BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version            BIGINT NOT NULL DEFAULT 0,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by              UUID REFERENCES users(id),
    updated_by              UUID REFERENCES users(id),

    CONSTRAINT chk_receipt_line_quantities CHECK (
        accepted_quantity >= 0 AND bonus_quantity >= 0 AND refused_quantity >= 0
    ),
    --: A line that neither accepted nor refused anything is a row about nothing.
    CONSTRAINT chk_receipt_line_records_something CHECK (
        accepted_quantity + refused_quantity > 0
    ),
    --: A refusal with no reason is a number a pharmacist cannot answer a distributor with.
    CONSTRAINT chk_receipt_line_refusal_says_why CHECK (
        refused_quantity = 0
        OR (refusal_reason IS NOT NULL AND btrim(refusal_reason) <> '')
    ),
    --: And a reason with no refusal is a client bug, not a fact about a delivery.
    CONSTRAINT chk_receipt_line_reason_needs_refusal CHECK (
        refused_quantity > 0 OR refusal_reason IS NULL
    ),
    --: Nothing arrived, so nothing was supplied with it: terms on a fully refused line would be
    --: money owed for goods the pharmacy does not have.
    CONSTRAINT chk_receipt_line_terms_need_goods CHECK (
        accepted_quantity > 0
        OR (bonus_quantity = 0 AND discount_amount = 0 AND freight_amount = 0)
    ),
    CONSTRAINT chk_receipt_line_money_nonnegative CHECK (
        unit_cost >= 0 AND gross_amount >= 0 AND discount_amount >= 0 AND freight_amount >= 0
        AND (cost_per_smallest_unit IS NULL OR cost_per_smallest_unit >= 0)
    ),
    --: The payable is the invoice for THIS delivery, and the database computes nothing on its own:
    --: it refuses a row where the three figures do not add up, whoever wrote it.
    CONSTRAINT chk_receipt_line_payable CHECK (
        payable_amount = gross_amount - discount_amount + freight_amount
    ),
    --: The gross is the goods at their price, half-up to the piastre (docs/money-rounding.md),
    --: so a receipt cannot state a gross that is not its own quantity times its own price.
    CONSTRAINT chk_receipt_line_gross CHECK (
        gross_amount = round(unit_cost * accepted_quantity, 2)
    ),
    --: A receipt somebody wrote states the conversion it used, or states nothing at all because
    --: nothing was accepted. A reconstructed one may state nothing even when goods were accepted:
    --: the conversion is read back out of the stock ledger, and a line whose movements were not
    --: found leaves it unknown rather than guessing.
    CONSTRAINT chk_receipt_line_pack_factor CHECK (
        (accepted_quantity = 0 AND pack_factor IS NULL)
        OR (accepted_quantity > 0 AND pack_factor > 0)
        OR (is_backfilled AND pack_factor IS NULL)
    ),
    --: The cost per sellable unit is present exactly when there was something to cost, on every
    --: receipt that was recorded rather than rebuilt.
    CONSTRAINT chk_receipt_line_cost CHECK (
        is_backfilled OR (accepted_quantity = 0) = (cost_per_smallest_unit IS NULL)
    )
);

COMMENT ON TABLE purchase_receipt_lines IS
    'One purchase line as one delivery delivered it: what was accepted, what the driver refused '
    'and why, and the money that delivery brought. The purchase line''s totals are the sum of '
    'these rows, which trg_purchase_receipt_line_totals enforces at commit.';

COMMENT ON COLUMN purchase_receipt_lines.refused_quantity IS
    'Units the driver took back: not stock, not owed, and not a correction to qty_ordered. The '
    'pharmacy still wants them, and closing the order short stays the pharmacist''s decision.';

COMMENT ON COLUMN purchase_receipt_lines.cost_per_smallest_unit IS
    'The batch price this delivery wrote: payable / ((accepted + bonus) x pack_factor). NULL on a '
    'line with nothing accepted, and on a receipt 20261226000100 reconstructed from a purchase '
    'line, where the price the old path actually wrote lives in medication_batches and recomputing '
    'it here would state a figure this row cannot check.';

COMMENT ON COLUMN purchase_receipt_lines.pack_factor IS
    'Smallest units inside one unit of the order''s packaging level, as this delivery converted '
    'them. On a reconstructed line it is read back out of the stock ledger (the purchase_in '
    'movements the old goods-in wrote for this order and product, divided by the units recorded on '
    'the line) rather than taken from medication_packaging.content_in_base_units, which is only '
    'backfilled for packaging rows that existed on 20261223001400: measured on this tree, a box '
    'created afterwards carries 1.000 where its own chain says 30.';

CREATE INDEX IF NOT EXISTS idx_purchase_receipt_lines_receipt
    ON purchase_receipt_lines (receipt_id);

-- The identity trigger reads a line's whole receipt set on every write, so this is the index it
-- reads through, and the one a reconciliation query uses.
CREATE INDEX IF NOT EXISTS idx_purchase_receipt_lines_item
    ON purchase_receipt_lines (purchase_item_id);

-- THE KEY NOW POINTS AT THE DOCUMENT IT PRODUCED. purchase_receipt_keys was the only row keyed
-- to a goods-in request (20261208000200), which is why a retry could answer with the order and
-- nothing else: there was no document to name. NULL on a key written before this migration, which
-- is a fact about history rather than an error - the retry still answers with the order.
ALTER TABLE purchase_receipt_keys
    ADD COLUMN IF NOT EXISTS purchase_receipt_id UUID REFERENCES purchase_receipts(id);

COMMENT ON COLUMN purchase_receipt_keys.purchase_receipt_id IS
    'The delivery this request wrote (20261226000100). NULL on a key written before receipts were '
    'documents: the retry then answers with the order, as it always did.';

-- THE DISCOUNT CAP, ADDED AFTER THE BACKFILL AND VALIDATED WHEN THE DATA IS CLEAN.
-- chk_po_item_discount_cap (20261225000100) is `discount_amount <= unit_cost * qty_received` and it
-- was added NOT VALID, so a tree whose history carries a discount larger than its goods keeps it.
-- The same rule belongs on the receipt line, and a reconstruction of such a row would break it, so
-- the constraint is added NOT VALID and validated only if nothing violates it: the migration must
-- not fail an upgrade over a row the operator has not been asked to fix yet.
ALTER TABLE purchase_receipt_lines
    DROP CONSTRAINT IF EXISTS chk_receipt_line_discount_cap;

ALTER TABLE purchase_receipt_lines
    ADD CONSTRAINT chk_receipt_line_discount_cap
    CHECK (discount_amount <= gross_amount) NOT VALID;

-- ============================================================================
-- The reconstruction, before the constraints that police it
-- ============================================================================
--
-- Run BEFORE the discount cap is validated, for the reason above, and before the identity triggers
-- exist so it is not fighting them: one receipt per already-received order, one line per received
-- purchase line, carrying exactly the accumulated figures. Every row it writes satisfies the
-- payable and gross identities by construction, because it computes them the same way.
-- WHAT THE RECONSTRUCTION DOES NOT TAKE FROM medication_packaging.content_in_base_units, and why
-- this was measured rather than assumed: that column is backfilled once, for the packaging rows
-- that existed when 20261223001400 ran. A packaging row created afterwards keeps its default of
-- 1.000. Measured on this tree at the tip, on a box of three strips of ten tablets created by the
-- receiving tests: the box row reads content_in_base_units = 1.000 while its own chain says 30.
-- So the conversion is read back out of the STOCK LEDGER instead - the purchase_in movements the
-- old goods-in wrote for this order and this product, summed and divided by the units the line
-- records - which is what that delivery actually converted, not what a column was supposed to
-- hold. A line whose movements are not found keeps pack_factor NULL rather than a guess.

WITH reconstructable AS (
    SELECT pi.purchase_order_id,
           pi.branch_id,
           MAX(pi.updated_at)::date AS received_on
      FROM purchase_items pi
     WHERE pi.qty_received > 0
        OR pi.bonus_quantity > 0
        OR pi.discount_amount > 0
        OR pi.freight_amount > 0
     GROUP BY pi.purchase_order_id, pi.branch_id
),
numbered AS (
    SELECT r.purchase_order_id,
           r.branch_id,
           r.received_on,
           'RCP-' || to_char(r.received_on, 'YYYYMMDD') || '-' ||
           lpad(
               (row_number() OVER (
                   PARTITION BY r.branch_id, r.received_on
                   ORDER BY r.purchase_order_id
               ))::text,
               4, '0'
           ) AS receipt_number
      FROM reconstructable r
),
-- What the old goods-in actually put on the shelf for each line: the purchase_in movements it
-- wrote against this order for this product, in smallest units.
received_units AS (
    SELECT pi.id AS item_id, SUM(sm.quantity_delta) AS units
      FROM purchase_items pi
      JOIN medication_batches b
        ON b.medication_id = pi.medication_id
       AND b.branch_id = pi.branch_id
      JOIN stock_movements sm
        ON sm.batch_id = b.id
       AND sm.reference_type = 'purchase_order'
       AND sm.reference_id = pi.purchase_order_id
       AND sm.movement_type = 'purchase_in'
       AND NOT sm.is_deleted
     GROUP BY pi.id
),
inserted AS (
    INSERT INTO purchase_receipts (
        branch_id, purchase_order_id, supplier_id, receipt_number, delivery_note_ref,
        received_on, received_by, note, is_backfilled
    )
    SELECT n.branch_id,
           n.purchase_order_id,
           po.supplier_id,
           n.receipt_number,
           NULL,
           n.received_on,
           NULL,
           'Reconstructed by 20261226000100 from the purchase line: this order was received '
           'before a delivery was a document, so its number, its delivery note and who received '
           'it were never recorded. The figures are the line''s accumulated totals - exact for an '
           'order that arrived in one delivery, a sum for one that arrived in several.',
           TRUE
      FROM numbered n
      JOIN purchase_orders po ON po.id = n.purchase_order_id
    RETURNING id, purchase_order_id
)
INSERT INTO purchase_receipt_lines (
    receipt_id, purchase_item_id, accepted_quantity, bonus_quantity, refused_quantity,
    refusal_reason, unit_cost, pack_factor, gross_amount, discount_amount, freight_amount,
    payable_amount, cost_per_smallest_unit, batch_id, is_backfilled
)
SELECT i.id,
       pi.id,
       pi.qty_received,
       pi.bonus_quantity,
       0,
       NULL,
       pi.unit_cost,
       CASE
           WHEN pi.qty_received > 0 AND ru.units IS NOT NULL
           THEN round(ru.units / pi.qty_received, 3)
       END,
       round(pi.unit_cost * pi.qty_received, 2),
       pi.discount_amount,
       pi.freight_amount,
       round(pi.unit_cost * pi.qty_received, 2) - pi.discount_amount + pi.freight_amount,
       NULL,
       NULL,
       TRUE
  FROM inserted i
  JOIN purchase_items pi ON pi.purchase_order_id = i.purchase_order_id
  LEFT JOIN received_units ru ON ru.item_id = pi.id
 WHERE pi.qty_received > 0
    OR pi.bonus_quantity > 0
    OR pi.discount_amount > 0
    OR pi.freight_amount > 0;

DO $$
DECLARE
    bad BIGINT;
BEGIN
    SELECT count(*) INTO bad
      FROM purchase_receipt_lines
     WHERE discount_amount > gross_amount;

    IF bad = 0 THEN
        ALTER TABLE purchase_receipt_lines VALIDATE CONSTRAINT chk_receipt_line_discount_cap;
    ELSE
        RAISE WARNING 'chk_receipt_line_discount_cap left NOT VALID: % reconstructed receipt line(s) carry a discount larger than their goods. Reconcile them, then run ALTER TABLE purchase_receipt_lines VALIDATE CONSTRAINT chk_receipt_line_discount_cap;', bad;
    END IF;
END
$$;

-- ============================================================================
-- The identity: a purchase line's totals ARE the sum of its receipts
-- ============================================================================
CREATE OR REPLACE FUNCTION assert_purchase_item_totals_are_its_receipts(p_item UUID)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    recorded RECORD;
    summed RECORD;
BEGIN
    SELECT qty_received, bonus_quantity, discount_amount, freight_amount
      INTO recorded
      FROM purchase_items
     WHERE id = p_item;

    -- The line is gone (a hard delete of an order and its lines): there is nothing to reconcile
    -- against, and refusing the delete here would make the row undeletable for the wrong reason.
    IF NOT FOUND THEN
        RETURN;
    END IF;

    SELECT COALESCE(SUM(accepted_quantity), 0) AS accepted,
           COALESCE(SUM(bonus_quantity), 0)    AS bonus,
           COALESCE(SUM(discount_amount), 0)   AS discount,
           COALESCE(SUM(freight_amount), 0)    AS freight
      INTO summed
      FROM purchase_receipt_lines
     WHERE purchase_item_id = p_item;

    IF recorded.qty_received <> summed.accepted THEN
        RAISE EXCEPTION
            'purchase line % records % received but its receipts add up to %: a line''s totals are the sum of its receipts, so the receipt is missing or the line was edited without one',
            p_item, recorded.qty_received, summed.accepted
            USING ERRCODE = 'check_violation';
    END IF;
    IF recorded.bonus_quantity <> summed.bonus THEN
        RAISE EXCEPTION
            'purchase line % records bonus % but its receipts add up to %',
            p_item, recorded.bonus_quantity, summed.bonus
            USING ERRCODE = 'check_violation';
    END IF;
    IF recorded.discount_amount <> summed.discount THEN
        RAISE EXCEPTION
            'purchase line % records discount % but its receipts add up to %',
            p_item, recorded.discount_amount, summed.discount
            USING ERRCODE = 'check_violation';
    END IF;
    IF recorded.freight_amount <> summed.freight THEN
        RAISE EXCEPTION
            'purchase line % records freight % but its receipts add up to %',
            p_item, recorded.freight_amount, summed.freight
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

COMMENT ON FUNCTION assert_purchase_item_totals_are_its_receipts(UUID) IS
    'Refuses a purchase line whose received quantity, bonus, discount or freight is not the sum of '
    'its receipt lines. Called at commit by the two deferred constraint triggers below, because a '
    'receipt line and the line it moves are written in one transaction and in either order.';

CREATE OR REPLACE FUNCTION purchase_receipt_line_moves_its_item()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    receipt_is_backfilled BOOLEAN;
BEGIN
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        SELECT is_backfilled INTO receipt_is_backfilled
          FROM purchase_receipts
         WHERE id = NEW.receipt_id;

        -- The line's own flag decides which figures it is allowed to leave out, so it has to
        -- agree with the document it belongs to. A line that calls itself reconstructed under a
        -- receipt somebody wrote would be a way around chk_receipt_line_cost.
        IF receipt_is_backfilled IS DISTINCT FROM NEW.is_backfilled THEN
            RAISE EXCEPTION
                'receipt line % is_backfilled=% but its receipt says %: a line is reconstructed exactly when the delivery it belongs to is',
                NEW.id, NEW.is_backfilled, receipt_is_backfilled
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    IF TG_OP IN ('UPDATE', 'DELETE') AND OLD.purchase_item_id IS NOT NULL THEN
        PERFORM assert_purchase_item_totals_are_its_receipts(OLD.purchase_item_id);
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') AND NEW.purchase_item_id IS NOT NULL THEN
        PERFORM assert_purchase_item_totals_are_its_receipts(NEW.purchase_item_id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION purchase_item_totals_follow_its_receipts()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM assert_purchase_item_totals_are_its_receipts(NEW.id);
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_purchase_receipt_line_totals ON purchase_receipt_lines;

CREATE CONSTRAINT TRIGGER trg_purchase_receipt_line_totals
    AFTER INSERT OR UPDATE OR DELETE ON purchase_receipt_lines
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION purchase_receipt_line_moves_its_item();

-- The other direction: a purchase line edited by hand into a figure its receipts do not add up to.
-- qty_received is the one column forbid_financial_update lets move, so this is what stops that
-- exception from becoming a way to invent received stock.
DROP TRIGGER IF EXISTS trg_purchase_item_totals_are_receipts ON purchase_items;

CREATE CONSTRAINT TRIGGER trg_purchase_item_totals_are_receipts
    AFTER INSERT OR UPDATE ON purchase_items
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION purchase_item_totals_follow_its_receipts();

-- A receipt is a document: it says what happened at the door, and what happened at the door does
-- not change. Corrections are a new document, exactly as they are for every other money row
-- (20261212001700). The function is the one that already exists - its CASE names no table for
-- these two, so they fall to the bookkeeping-only branch and every column is frozen.
-- WHY THIS IS ITS OWN FUNCTION AND NOT forbid_financial_update(), which was the first version:
-- that function reads NEW.qty_received in its conditional exception (20261225000100), and PL/pgSQL
-- resolves the record's fields before it evaluates the guard around them, so on a table with no
-- qty_received column the trigger raises "record new has no field qty_received" instead of the
-- sentence it means to say. Found by running the refusal test, not by reading. Attaching it here
-- would have needed a qty_received column on a delivery document, or a change to a shared guard two
-- other lanes are writing through, so the rule is restated for these two tables and nothing else
-- in the tree is touched.
--
-- RECOMMENDATION, NOT DONE HERE: forbid_financial_update() should say what it means when its
-- subject is absent - test that the record HAS qty_received before reading it (a `to_jsonb(NEW) ?
-- 'qty_received'` guard, or a TG_ARGV naming the column), or refuse to attach to a table that does
-- not carry it. Either makes the guard reusable by the next document-shaped table instead of
-- leaving the same trap for the next lane. That is a change to a shared guard two lanes are
-- writing through tonight, so it belongs to its own patch, not to this one.
CREATE OR REPLACE FUNCTION forbid_purchase_receipt_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
BEGIN
    IF (to_jsonb(NEW) - bookkeeping) = (to_jsonb(OLD) - bookkeeping) THEN
        RETURN NEW;
    END IF;

    RAISE EXCEPTION
        'a delivery document is append-only: record a new receipt for %, do not edit the one that was signed',
        TG_TABLE_NAME;
END;
$$;

DROP TRIGGER IF EXISTS trg_purchase_receipts_no_update ON purchase_receipts;

CREATE TRIGGER trg_purchase_receipts_no_update
    BEFORE UPDATE ON purchase_receipts
    FOR EACH ROW EXECUTE FUNCTION forbid_purchase_receipt_update();

DROP TRIGGER IF EXISTS trg_purchase_receipt_lines_no_update ON purchase_receipt_lines;

CREATE TRIGGER trg_purchase_receipt_lines_no_update
    BEFORE UPDATE ON purchase_receipt_lines
    FOR EACH ROW EXECUTE FUNCTION forbid_purchase_receipt_update();

-- One self-check the migration runs on itself, so a reconstruction that missed a row is reported
-- here instead of surfacing as a refused goods-in months later. It cannot fire on a tree that has
-- no received purchase lines, and it should never fire at all: every received line got a receipt
-- line above.
DO $$
DECLARE
    orphaned BIGINT;
BEGIN
    SELECT count(*) INTO orphaned
      FROM purchase_items pi
     WHERE pi.qty_received <> COALESCE((
               SELECT SUM(l.accepted_quantity) FROM purchase_receipt_lines l
                WHERE l.purchase_item_id = pi.id
           ), 0);

    IF orphaned <> 0 THEN
        RAISE WARNING '% purchase_items row(s) are not the sum of their receipt lines after the reconstruction. Every later write to such a row will be refused by trg_purchase_item_totals_are_receipts: reconcile them with a receipt line of their own.', orphaned;
    END IF;
END
$$;
