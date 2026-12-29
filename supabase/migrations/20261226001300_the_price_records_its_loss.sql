-- 20261226001300_the_price_records_its_loss.sql
-- The below-cost rule at the PRICE-SETTING end, and one reader across both ends.
--
-- `below_cost_acknowledgements` records a CASHIER accepting a sale at a loss, with the
-- figures frozen at the sale. Nothing recorded a MANAGER setting a price that makes every
-- sale of that pack a loss: the till met a rule, the person who caused it met nothing.
--
-- The two are deliberately different tables, because they are different acts:
--   * below_cost_acknowledgements — a sale happened at a loss, per invoice line;
--   * price_below_cost_acknowledgements — a price was SET below cost, per pack.
-- Merging them would blur the distinction that makes either useful.
--
-- What must not exist is a report that reads one and not the other, so
-- `below_cost_ledger` is the single reader: who set or accepted a loss-making price, when,
-- and at what figures, across both. Any screen or report about losses reads THIS.

CREATE TABLE price_below_cost_acknowledgements (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID REFERENCES branches(id),           -- NULL: a catalog-wide price
    packaging_id        UUID NOT NULL REFERENCES medication_packaging(id),
    medication_id       UUID REFERENCES medications(id),
    price_version_id    UUID REFERENCES catalog_price_versions(id),
    -- The figures frozen at the moment the price was set: a later cost correction must not
    -- rewrite what was decided here, for the same reason the sale-side row freezes its own.
    selling_price       NUMERIC(12, 2) NOT NULL,
    cost                NUMERIC(12, 2) NOT NULL,
    difference          NUMERIC(12, 2) NOT NULL,
    price_source        VARCHAR(20) NOT NULL,
    -- 'user' | 'import' | 'pipeline': an import accepts these in bulk, and the listing below
    -- is how a person finds them afterwards instead of grepping a log.
    approved_kind       VARCHAR(20) NOT NULL DEFAULT 'user',
    acknowledged_by     UUID REFERENCES users(id),
    acknowledged_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_price_below_cost_below CHECK (selling_price < cost),
    CONSTRAINT chk_price_below_cost_difference CHECK (difference = selling_price - cost)
);

CREATE TRIGGER trg_price_below_cost_touch BEFORE UPDATE ON price_below_cost_acknowledgements
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The import listing: "what did this import accept at a loss", without a log grep.
CREATE INDEX idx_price_below_cost_kind
    ON price_below_cost_acknowledgements (approved_kind, acknowledged_at DESC)
    WHERE NOT is_deleted;
CREATE INDEX idx_price_below_cost_pack
    ON price_below_cost_acknowledgements (packaging_id) WHERE NOT is_deleted;

COMMENT ON TABLE price_below_cost_acknowledgements IS
    'A price SET below the recorded cost. The sale-side twin is below_cost_acknowledgements; '
    'read both through the below_cost_ledger view, never one alone.';

-- THE SINGLE READER. Two tables, one shape: what happened, who did it, when, and the money.
-- `kind` is the distinction kept visible rather than erased: a price that made losses
-- possible, or a sale that took one.
CREATE VIEW below_cost_ledger AS
SELECT
    'price_set'::text        AS kind,
    a.branch_id,
    a.medication_id,
    a.packaging_id,
    NULL::UUID               AS invoice_id,
    NULL::UUID               AS invoice_item_id,
    a.selling_price,
    a.cost,
    a.difference             AS loss_amount,
    a.price_source           AS source,
    a.approved_kind          AS approved_kind,
    a.acknowledged_by        AS actor_id,
    a.acknowledged_at        AS occurred_at
FROM price_below_cost_acknowledgements a
WHERE NOT a.is_deleted
UNION ALL
SELECT
    'sale_accepted'::text    AS kind,
    b.branch_id,
    b.medication_id,
    NULL::UUID               AS packaging_id,
    b.invoice_id,
    b.invoice_item_id,
    b.revenue_amount         AS selling_price,
    b.cost_amount            AS cost,
    b.loss_amount,
    'sale'::text             AS source,
    'sale'::text             AS approved_kind,
    b.acknowledged_by        AS actor_id,
    b.acknowledged_at        AS occurred_at
FROM below_cost_acknowledgements b
WHERE NOT b.is_deleted;

COMMENT ON VIEW below_cost_ledger IS
    'One row per loss-making act, whichever end it happened at: a price set below cost, or a '
    'sale accepted below cost. The one thing a report or screen about losses should read.';
