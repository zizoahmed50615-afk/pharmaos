-- 20261222120000_below_cost_sale_policy.sql
-- A sale whose price is below what the stock cost is a decision, not an accident.
--
-- Why this exists: nothing in the tree compared a line's price with the cost the sale itself
-- freezes into invoice_items.unit_cost. A 10.00 sale of an item that cost 12.00 was accepted at
-- the counter, the customer walked out with it, and the loss appeared - if at all - in a margin
-- report read days later by somebody who could no longer remember the sale. That is the wrong
-- moment to find out: the person holding the box is the only one who knows whether the price on
-- the shelf is a deliberate loss leader or a stale price nobody has corrected.
--
-- What the rule is, and why each part is shaped this way:
--
-- 1. THE DEFAULT IS A WARNING THE CASHIER CAN CLEAR, NOT A REFUSAL. A pharmacy sells at a loss
--    on purpose (an expiring line, a price match, a promotion, a prescription the owner wants to
--    keep). A product that refuses those at the counter is a product the pharmacist works around,
--    and a workaround leaves no record at all. So the sale is refused once, with the lines named,
--    and completes when the till resubmits carrying an explicit per-line acknowledgement - the
--    same shape `acknowledge_oversell` already uses, for the same reason: a client cannot trip
--    the rule by omitting a flag, only by saying so.
--
-- 2. THE OWNER MAY TURN IT INTO A HARD REFUSAL. `settings.refuse_sales_below_cost` is per branch
--    and defaults to FALSE. An owner who wants "never below cost, whatever the cashier says" gets
--    a refusal no acknowledgement can clear. The default is the permissive one because a branch
--    whose owner never touched the setting must still be able to serve the customer in front of
--    them.
--
-- 3. THE COST FIGURE IS NOT IN THE WARNING FOR EVERYONE. `reports.financial` is the single rule
--    that decides who may see cost (services/financial_redaction.py). A cashier sees that the
--    price is below cost and which line it is; the number is in the payload only for a caller
--    that holds the permission. The acknowledgement row below is internal: it always carries the
--    figure, because a record that cannot say how much was lost is not a record.
--
-- 4. THE ACKNOWLEDGEMENT IS RECORDED, PER LINE, WITH ITS NUMBERS FROZEN. Like oversell_variances,
--    the row is written inside the sale's own transaction: an acknowledgement that survives a
--    failed sale would be a decision recorded about a sale that never happened, and one written
--    in a second transaction could be lost while the sale stands.

-- ---------------------------------------------------------------------------
-- 1) The owner's policy: warn (default) or refuse.
-- ---------------------------------------------------------------------------
ALTER TABLE settings
    ADD COLUMN IF NOT EXISTS refuse_sales_below_cost BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN settings.refuse_sales_below_cost IS
    'When TRUE a sale line priced below its recorded cost is refused outright and no cashier '
    'acknowledgement can clear it. When FALSE (the default) the sale is refused once with the '
    'lines named and completes when the till acknowledges them; the acknowledgement is recorded '
    'in below_cost_acknowledgements.';

-- ---------------------------------------------------------------------------
-- 2) The acknowledgement row - the number the owner actually needs.
-- ---------------------------------------------------------------------------
CREATE TABLE below_cost_acknowledgements (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    invoice_id          UUID NOT NULL REFERENCES invoices(id),
    -- The invoice_items slice whose price sat below its cost. One row per slice, because a
    -- sale line is written one row per batch slice and each slice carries its own cost.
    invoice_item_id     UUID NOT NULL REFERENCES invoice_items(id),
    medication_id       UUID NOT NULL REFERENCES medications(id),
    -- NULL on the unbatched slice of an acknowledged oversell: nothing came off a batch, and the
    -- cost is the last known one (the same figure the invoice item carries).
    batch_id            UUID REFERENCES medication_batches(id),

    -- All quantities at the invoice item's own unit (qty_smallest), so nothing here needs a
    -- conversion nobody wrote down.
    quantity_smallest   DECIMAL(12,3) NOT NULL,
    -- The batch's cost per smallest unit at the moment of the sale - the same figure
    -- invoice_items.unit_cost froze - and the three money figures derived from it.
    unit_cost           DECIMAL(14,4) NOT NULL,
    cost_amount         DECIMAL(14,2) NOT NULL,
    revenue_amount      DECIMAL(14,2) NOT NULL,
    loss_amount         DECIMAL(14,2) NOT NULL,

    acknowledged_by     UUID NOT NULL REFERENCES users(id),
    acknowledged_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    -- A row that is not actually below cost is a row that lies about the sale, and a loss that
    -- is not the difference between the two figures is a loss nobody can recompute.
    CONSTRAINT chk_below_cost_is_below
        CHECK (revenue_amount < cost_amount AND loss_amount > 0),
    CONSTRAINT chk_below_cost_arithmetic
        CHECK (loss_amount = cost_amount - revenue_amount),
    CONSTRAINT chk_below_cost_quantity CHECK (quantity_smallest > 0 AND unit_cost >= 0)
);

CREATE TRIGGER trg_below_cost_acknowledgements_touch BEFORE UPDATE ON below_cost_acknowledgements
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The owner reads this by period and branch: "what did we sell below cost this month".
CREATE INDEX idx_below_cost_acknowledgements_period
    ON below_cost_acknowledgements (branch_id, acknowledged_at)
    WHERE NOT is_deleted;

-- One acknowledgement per slice: a second row for the same slice would double the recorded loss.
CREATE UNIQUE INDEX uq_below_cost_acknowledgements_item
    ON below_cost_acknowledgements (invoice_item_id)
    WHERE NOT is_deleted;

COMMENT ON TABLE below_cost_acknowledgements IS
    'One row per sale slice whose price was below the cost that slice carried, written when the '
    'till acknowledged it inside the sale transaction. It is the record that turns "we lost money '
    'somewhere" into who, when, which product, and how much.';
