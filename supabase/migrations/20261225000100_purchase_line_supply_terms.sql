-- 20261225000100 — a purchase line records what was actually supplied, so the cost of a
-- sellable unit becomes a fact and the payable stays what the distributor will invoice.
--
-- WHAT WAS MISSING, MEASURED. purchase_items carried unit_cost and line_total and nothing else:
-- no bonus or free units, no discount, no freight, no per-line tax (20260711001200, widened by
-- 20261204000200, read at 4861b93b; grep for bonus, discount and freight over the purchasing
-- migrations and services returns nothing). Receiving converted unit_cost to the batch price and
-- booked the payable as unit_cost x quantity. So a distributor's "10 + 2" had two bad answers and
-- no good one: book the debt on twelve units and overstate what is owed by two, or lower the unit
-- price by hand, which makes the line disagree with the approved price it was ordered against and
-- corrupts the margin of every sale of that stock.
--
-- THE TWO FIGURES THIS SPLITS, stated once so a reader does not have to infer them:
--
--   payable        = unit_cost x qty_received - discount_amount + freight_amount
--   sellable units = qty_received + bonus_quantity, at the line's own packaging level
--   cost per smallest unit = payable / (sellable units x pack factor)
--
-- The payable is money owed and must equal the distributor's invoice: bonus units are free, so
-- they add no debt, and a discount is money off that invoice while freight is money added to it.
-- The cost per sellable unit is the cost basis, and it is the same money divided by the units
-- that money bought, bonus included. The two are computed in one place,
-- services/purchase_cost_service.py, and its docstring carries the formula.
--
-- WHY THE BATCH QUANTITY GROWS WITH THE BONUS. medication_batches is the quantity ledger: a
-- bonus box is physically on the shelf and must be sellable, so the batch written at receipt is
-- (quantity + bonus) x factor units at the effective price. That keeps the identity the accounting
-- wants, stock value written at receipt = payable, instead of twelve boxes valued at ten boxes'
-- price with two of them unaccounted for.
--
-- WHY THE COLUMNS ACCUMULATE, LIKE qty_received DOES. One order line can arrive in several
-- deliveries, and each delivery has its own invoice, its own bonus and its own freight. The line
-- therefore holds the running actuals and each receipt adds to them; a line received 5 + 1 and
-- then 5 + 1 carries bonus 2 and the sum of both invoices, which is what the line's own cost
-- arithmetic needs.
--
-- WHY THERE IS NO discount_percent COLUMN. A percent is how a supplier quotes a term, not a fact
-- the line can hold once it has been received twice at two different percentages: the column would
-- have to lie about one of the deliveries. The API accepts a percent as input and converts it to
-- money (half-up to the piastre, docs/money-rounding.md), and the money is what is stored, because
-- the money is what the payable and the cost basis use.
--
-- NOT A SUPPLIER-OFFER TABLE. This records what one delivery actually cost. A quote per supplier
-- per item, comparable before ordering, is a different table and a later step.
--
-- NOT THE RECEIPT DOCUMENT EITHER, and that gap is named here so it does not disappear. There is
-- still no row that IS a delivery: a goods-in writes N batches, updates N lines and posts one
-- payable, and the only thing keyed to the request is purchase_receipt_keys. So a delivery has no
-- number of its own, no rejected quantity, no delivery-note reference and nowhere to record what
-- the driver refused. One row per delivery carrying those is the next shape, and it belongs in its
-- own change: it is a document, not a column, and it would let these figures be written once
-- instead of accumulated. It is deliberately not done here, where the job is to make the cost of a
-- sellable unit computable from what already exists.

ALTER TABLE purchase_items
    ADD COLUMN IF NOT EXISTS bonus_quantity NUMERIC(12, 3) NOT NULL DEFAULT 0;

ALTER TABLE purchase_items
    ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(12, 2) NOT NULL DEFAULT 0;

ALTER TABLE purchase_items
    ADD COLUMN IF NOT EXISTS freight_amount NUMERIC(12, 2) NOT NULL DEFAULT 0;

COMMENT ON COLUMN purchase_items.bonus_quantity IS
    'Free units supplied with this line at its own packaging level, accumulated over its receipts. '
    'They are sellable stock and they are not money owed: receiving writes them into the batch '
    'quantity, never into the payable.';

COMMENT ON COLUMN purchase_items.discount_amount IS
    'Money taken off this line by the distributor, accumulated over its receipts. Reduces the '
    'payable and the cost per sellable unit together. A percent quoted on the invoice is converted '
    'to this figure at receipt; the percent itself is not stored, because a line received twice at '
    'two percentages has no single true one.';

COMMENT ON COLUMN purchase_items.freight_amount IS
    'Money the distributor charged to deliver this line, accumulated over its receipts. Increases '
    'the payable and the cost per sellable unit: goods that cost money to reach the shelf did not '
    'cost only their unit price.';

-- Every amount here is money off or money added, so a negative one is a second, hidden price
-- column. NOT VALID first, then validated in a guarded block: the columns are added with a zero
-- default, so a tree that has received stock validates immediately and one that somehow carries a
-- negative value is left NOT VALID with a sentence saying which table to reconcile.
ALTER TABLE purchase_items
    DROP CONSTRAINT IF EXISTS chk_po_item_bonus_quantity;

ALTER TABLE purchase_items
    ADD CONSTRAINT chk_po_item_bonus_quantity
    CHECK (bonus_quantity >= 0) NOT VALID;

ALTER TABLE purchase_items
    DROP CONSTRAINT IF EXISTS chk_po_item_discount_amount;

ALTER TABLE purchase_items
    ADD CONSTRAINT chk_po_item_discount_amount
    CHECK (discount_amount >= 0) NOT VALID;

ALTER TABLE purchase_items
    DROP CONSTRAINT IF EXISTS chk_po_item_freight_amount;

ALTER TABLE purchase_items
    ADD CONSTRAINT chk_po_item_freight_amount
    CHECK (freight_amount >= 0) NOT VALID;

-- A discount larger than the goods it discounts is not a discount, it is a negative price, and the
-- payable would go down for stock that arrived. The database holds the same rule the service
-- applies per receipt, so a direct write meets it too.
ALTER TABLE purchase_items
    DROP CONSTRAINT IF EXISTS chk_po_item_discount_cap;

ALTER TABLE purchase_items
    ADD CONSTRAINT chk_po_item_discount_cap
    CHECK (discount_amount <= unit_cost * qty_received) NOT VALID;

DO $$
DECLARE
    bad BIGINT;
BEGIN
    SELECT count(*) INTO bad
    FROM purchase_items
    WHERE bonus_quantity < 0
       OR discount_amount < 0
       OR freight_amount < 0
       OR discount_amount > unit_cost * qty_received;

    IF bad = 0 THEN
        ALTER TABLE purchase_items VALIDATE CONSTRAINT chk_po_item_bonus_quantity;
        ALTER TABLE purchase_items VALIDATE CONSTRAINT chk_po_item_discount_amount;
        ALTER TABLE purchase_items VALIDATE CONSTRAINT chk_po_item_freight_amount;
        ALTER TABLE purchase_items VALIDATE CONSTRAINT chk_po_item_discount_cap;
    ELSE
        RAISE WARNING 'purchase supply-term constraints left NOT VALID: % purchase_items row(s) carry a negative bonus, discount or freight, or a discount larger than the line. Reconcile them, then validate the four chk_po_item_* constraints by hand.', bad;
    END IF;
END
$$;

-- THE UPDATE GUARD, EXTENDED CONDITIONALLY. This is the part a reviewer should read first.
-- `forbid_financial_update` (20261212001700, body replaced by 20261220000300) freezes a
-- purchase_items row except for bookkeeping and `qty_received`, and it refused the first version of
-- this change outright: "financial rows are append-only". Nothing in the audit, the brief or the
-- migration comments said so; running it against a real database did.
--
-- The three new columns are money, and a guard whose exception list includes money columns has
-- already been weakened. So they are NOT added to the unconditional list. They may change only in a
-- statement that also RAISES `qty_received`, which is the one write that is legitimate here: a
-- delivery arriving and bringing its terms with it. Everything else is refused exactly as before,
-- and an after-the-fact correction of a discount is still a reversing entry, which is what the
-- guard's own message tells the reader to make.
--
-- The distinction is deliberate and it is not "the same kind of fact as qty_received": qty_received
-- is a quantity that accumulates, while these are money, and money must not be editable except in
-- the transaction where a quantity accumulates with it.
CREATE OR REPLACE FUNCTION forbid_financial_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    bookkeeping TEXT[] := ARRAY['updated_at', 'updated_by', 'sync_version'];
    mutable TEXT[];
    supplied TEXT[];
BEGIN
    mutable := CASE TG_TABLE_NAME
        WHEN 'invoices' THEN bookkeeping || ARRAY['customer_id', 'status', 'created_at']
        WHEN 'invoice_items' THEN bookkeeping || ARRAY['unit_cost']
        WHEN 'purchase_items' THEN bookkeeping || ARRAY['qty_received']
        ELSE bookkeeping
    END;

    IF (to_jsonb(NEW) - mutable) = (to_jsonb(OLD) - mutable) THEN
        RETURN NEW;
    END IF;

    -- A goods-in may write what the delivery brought (20261225000100), and only a goods-in:
    -- the row must gain paid units in the same statement. A statement that edits a discount,
    -- a bonus or freight without receiving anything stays refused.
    IF TG_TABLE_NAME = 'purchase_items' AND NEW.qty_received > OLD.qty_received THEN
        supplied := mutable || ARRAY['bonus_quantity', 'discount_amount', 'freight_amount'];
        IF (to_jsonb(NEW) - supplied) = (to_jsonb(OLD) - supplied) THEN
            RETURN NEW;
        END IF;
    END IF;

    RAISE EXCEPTION
        'financial rows are append-only: correct % by a reversing entry, not by UPDATE',
        TG_TABLE_NAME;
END;
$$;
