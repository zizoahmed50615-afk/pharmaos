-- 20261218000100_oversell_variance.sql
-- A sale may dispense more than the shelf records, when a human says so, and the difference is
-- a VARIANCE - not a debt and not a backorder. The map was wrong and the shelf was right.
--
-- Why this exists: an Egyptian pharmacy's stock map is routinely wrong. A cashier holding the
-- box knows it is there, and a product that refuses the sale because a number disagrees costs
-- the pharmacy money every week. But the refusal is not the only wrong answer: the current code
-- raises E-STK-001 and persists nothing, so the sale cannot complete at all. The customer is
-- standing at the counter, the box is in the cashier's hand, and the screen says no.
--
-- What the ledger does, and why each part is shaped this way:
--
-- 1. THE INVOICE LINE CARRIES THE FULL QUANTITY SOLD. Revenue, VAT and the e-receipt are
--    computed on what left the shelf and what the customer paid. Nothing about the shortfall is
--    visible to the customer, so nothing about it appears on the receipt.
--
-- 2. THE STOCK ROW GOES TO ZERO AND NEVER NEGATIVE. A negative on-hand is not a quantity, it is
--    a complaint. FEFO depletes what exists; the unbatched part decrements nothing, which is
--    what keeps branch_inventory.cached_quantity at 0 rather than at -354.
--
-- 3. THE SHORTFALL CARRIES NO BATCH REFERENCE. Invoice rows are already written one per batch
--    slice, so an oversold line is its allocated slices plus ONE row whose batch_id is NULL and
--    whose unbatched_quantity is the shortfall. That is why batch_id becomes nullable and why
--    the unbatched quantity is an explicit column rather than something inferred from a null:
--    a null batch on its own cannot distinguish "none allocated" from "not yet allocated" from
--    "allocated, but the batch was deleted", and only the first of those is this.
--
--    The alternative - splitting the sold line into two rows, one batched and one not - was
--    rejected: one line was sold, and some of it came from batches. That is one fact with an
--    allocation detail. Two rows would print two lines on the receipt, split the VAT
--    breakdown, make returns guess which row to return against, and put a line in the FEFO
--    history that never existed as a line.
--
-- 4. THE VARIANCE IS RECORDED, WITH ITS COST. unit_cost is the LAST KNOWN batch cost for the
--    medicine, because that is the best estimate available and it must be stated rather than
--    left at zero: a zero cost on 354 units silently inflates the margin report, and the margin
--    report is the number the owner will believe. shortfall_value is frozen at the sale, for
--    the same reason invoice_items.unit_cost is frozen.
--
-- 5. A RETURN AGAINST AN OVERSOLD LINE MUST NOT CREATE STOCK FROM NOTHING. The allocated
--    portion returns to its batches under the existing damaged/restock rules. The unbatched
--    portion returns to NOTHING - it decrements this table's shortfall, not a stock row. A
--    customer returning 480 of a sale where 126 came off the shelf must not leave the pharmacy
--    claiming 354 units that never existed; that is the same defect as the negative it was
--    meant to prevent, in the other direction, and a stock-take finds it months later.
--
-- 6. THE ACKNOWLEDGEMENT IS SERVER-SIDE AND PER LINE. quantity_asked and quantity_on_hand
--    travel with the line and the server refuses an oversell line that does not carry an
--    explicit acknowledgement, so a client cannot oversell by omitting a flag - only by saying
--    so. acknowledged_by and acknowledged_at make the decision attributable, which is what
--    separates a decision from a bug someone will argue about later.

-- ---------------------------------------------------------------------------
-- 1) The allocation becomes optional, and the unbatched part is explicit.
-- ---------------------------------------------------------------------------
ALTER TABLE invoice_items
    ALTER COLUMN batch_id DROP NOT NULL;

ALTER TABLE invoice_items
    ADD COLUMN unbatched_quantity DECIMAL(12,3) NOT NULL DEFAULT 0;

-- Exactly one of the two: a slice came from a batch, or it did not. A row with both is a row
-- that would double-count, and a row with neither is a row that describes nothing.
ALTER TABLE invoice_items
    ADD CONSTRAINT chk_invoice_items_allocation
    CHECK (
        (batch_id IS NOT NULL AND unbatched_quantity = 0)
        OR (batch_id IS NULL AND unbatched_quantity > 0)
    );

COMMENT ON COLUMN invoice_items.unbatched_quantity IS
    'Smallest units on this row that came from no batch, because the shelf held less than the '
    'sale and a cashier acknowledged the oversell. Zero on every normally allocated slice. A '
    'row with this > 0 has batch_id NULL by chk_invoice_items_allocation.';

-- ---------------------------------------------------------------------------
-- 2) The variance row - the number the pharmacy actually needs.
-- ---------------------------------------------------------------------------
CREATE TABLE oversell_variances (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    invoice_id          UUID NOT NULL REFERENCES invoices(id),
    -- The invoice_items row that carries the shortfall (the unbatched slice).
    invoice_item_id     UUID NOT NULL REFERENCES invoice_items(id),
    medication_id       UUID NOT NULL REFERENCES medications(id),

    -- All four quantities at the SAME unit as the invoice item's qty_smallest, so the report
    -- can subtract one from another without a conversion nobody wrote down.
    quantity_sold       DECIMAL(12,3) NOT NULL,
    quantity_allocated  DECIMAL(12,3) NOT NULL,
    shortfall           DECIMAL(12,3) NOT NULL,

    -- Frozen at the sale: the last known batch cost for this medicine, and the value of the
    -- shortfall at that cost. A later price correction must not rewrite this, for the same
    -- reason invoice_items.unit_cost is a snapshot.
    unit_cost           DECIMAL(12,4) NOT NULL,
    shortfall_value     DECIMAL(14,2) NOT NULL,

    acknowledged_by     UUID NOT NULL REFERENCES users(id),
    acknowledged_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_oversell_quantities
        CHECK (
            quantity_sold > 0
            AND quantity_allocated >= 0
            AND shortfall > 0
            AND quantity_allocated + shortfall = quantity_sold
        ),
    CONSTRAINT chk_oversell_value CHECK (shortfall_value >= 0 AND unit_cost >= 0)
);

CREATE TRIGGER trg_oversell_variances_touch BEFORE UPDATE ON oversell_variances
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The report asks for a period at a branch; the row is written once and read by period.
CREATE INDEX idx_oversell_variances_period
    ON oversell_variances (branch_id, acknowledged_at)
    WHERE NOT is_deleted;

-- A return against an oversold line decrements the variance rather than a stock row, so the
-- lookup is by the invoice item it belongs to.
CREATE UNIQUE INDEX uq_oversell_variances_item
    ON oversell_variances (invoice_item_id)
    WHERE NOT is_deleted;

COMMENT ON TABLE oversell_variances IS
    'One row per oversold sale line: how much was sold, how much the shelf actually held, and '
    'the value of the difference at the last known batch cost. A variance, not a debt and not a '
    'backorder. Returns against the unbatched part decrement this row and never a stock row.';
