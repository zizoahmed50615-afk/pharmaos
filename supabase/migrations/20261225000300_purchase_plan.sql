-- 20261225000300 — a purchase recommendation is a record, not a number on a screen.
--
-- WHAT WAS MISSING, MEASURED. The tree can store a purchase order, its lines and the money owed
-- on it (purchase_orders / purchase_items / supplier_ledger_entries) and it can store a decision
-- about a sale (discount_approvals, below_cost_acknowledgements: reason, actor, the figures
-- frozen at the moment of the decision). It could not store a RECOMMENDATION: the figures that
-- produced it, the version of the rule that produced them, who accepted, changed or rejected it,
-- or what was actually bought and sold afterwards. So an owner asked to spend money on a number
-- had no way to check the number, and the engine had no way to be judged - only trusted.
--
-- WHY TWO TABLES AND NOT ONE. A recommendation and the decision about it are different facts with
-- different authors. The recommendation is written by a rule, once, and never changes: if the
-- engine's figures were editable after the fact, "what the engine said" would be whatever the
-- last person left behind, and the comparison with what was bought would measure an edited
-- memory. The decision is written by a person, once, and is the record of authority. So the line
-- is immutable and the decision is append-only, and A LINE WITH NO DECISION ROW IS "PROPOSED" -
-- one source of truth for the state, nothing that can disagree with itself the way a status
-- column plus a decision row can.
--
-- WHY THE INPUTS ARE COLUMNS AND ALSO A JSON SNAPSHOT. The columns are the figures the product
-- itself reads, writes and compares (stock, in transit, sold in the window, the reorder point,
-- the packaging factor) and they are typed, so a query can reason over them and a wrong one is a
-- wrong number rather than a wrong string. `inputs` carries the rest of what the rule was given,
-- verbatim, so a later re-derivation can be compared field by field with what the rule actually
-- saw - which is the only way a rule change can be attributed to the rule rather than to the
-- data having moved underneath it.
--
-- WHAT THE UNITS ARE, because two conventions meet here. Every quantity in this table is in
-- SMALLEST UNITS except `suggested_qty` and `accepted_qty`, which are in the units of
-- `packaging_id` (the level the pharmacy orders at) - the same convention purchase_items already
-- uses for qty_ordered and unit_cost. `units_per_pack` is the factor between them, frozen at
-- write time from the packaging chain, so the comparison does not silently change when somebody
-- edits a pack size in the catalogue.

CREATE TABLE IF NOT EXISTS purchase_plan_lines (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    medication_id       UUID NOT NULL REFERENCES medications(id),
    -- The level the line recommends ordering at. NULL is not allowed: a quantity with no unit is
    -- a number nobody can order, and the screen would have to guess which pack it meant.
    packaging_id        UUID NOT NULL REFERENCES medication_packaging(id),
    -- No distributor chosen yet is a real state (the plan is about what to buy, the distributor is
    -- the next decision), so this is nullable and NULL means "not chosen", never "unknown".
    supplier_id         UUID REFERENCES suppliers(id),

    -- One run of the rule is one set of lines. The screen shows the newest run; the older ones
    -- stay, because a comparison with what was bought is only meaningful against the run that was
    -- acted on.
    run_id              UUID NOT NULL,
    --: The pharmacy's own day the rule computed on (invoices.business_day's convention), not the
    --: host's date: a run at 00:30 belongs to the day the pharmacy is still trading.
    as_of               DATE NOT NULL,
    rule_name           TEXT NOT NULL,
    rule_version        TEXT NOT NULL,

    -- The figures the rule used. All in smallest units.
    on_hand_qty         NUMERIC(14, 3) NOT NULL,
    on_order_qty        NUMERIC(14, 3) NOT NULL,
    sold_qty_window     NUMERIC(14, 3) NOT NULL,
    demand_window_days  INTEGER NOT NULL,
    --: NULL means the branch has no sales history for this item, which is a fact and not a zero:
    --: a single pharmacy that has not traded on this product yet has nothing to average.
    avg_daily_demand    NUMERIC(14, 4),
    --: NULL means "unknown", for the same reason. A number built from no history is worse than
    --: an absent one, because it reads as knowledge.
    days_of_cover       NUMERIC(10, 2),
    target_days_cover   INTEGER,
    reorder_point       NUMERIC(14, 3),
    min_stock_level     NUMERIC(14, 3),
    lead_time_days      INTEGER,
    --: Smallest units in one unit of packaging_id, frozen here (see the header).
    units_per_pack      NUMERIC(10, 3) NOT NULL,

    -- What it recommends, at packaging_id's level, and what one of those costs when the branch
    -- has bought it before. NULL cost means no purchase history to price it from - the line still
    -- tells the owner what to buy, and says the value is unknown rather than zero.
    suggested_qty       NUMERIC(14, 3) NOT NULL,
    unit_cost           NUMERIC(14, 4),

    --: Why this line exists, as a code the screen translates ('below_reorder', 'expiring',
    --: 'out_of_stock_with_demand', 'overstock' today). Deliberately not a CHECK: the engine may
    --: learn a new reason, and a constraint here would turn that into a migration. An unknown
    --: code is shown as itself beside a generic sentence, never dropped.
    reason_code         TEXT NOT NULL,
    --: Everything else the rule was given, verbatim, for re-derivation. Not indexed and not read
    --: by the product's own queries.
    inputs              JSONB NOT NULL DEFAULT '{}'::jsonb,
    --: How long after as_of this line is judged: the window the comparison with what was bought
    --: and sold uses. Stored per line because it is part of what the rule decided, not a global.
    review_horizon_days INTEGER NOT NULL DEFAULT 30,

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_purchase_plan_qty_positive CHECK (suggested_qty > 0),
    CONSTRAINT chk_purchase_plan_units_per_pack CHECK (units_per_pack > 0),
    CONSTRAINT chk_purchase_plan_stock_figures CHECK (
        on_hand_qty >= 0 AND on_order_qty >= 0 AND sold_qty_window >= 0
    ),
    CONSTRAINT chk_purchase_plan_windows CHECK (
        demand_window_days > 0 AND review_horizon_days > 0
    ),
    CONSTRAINT chk_purchase_plan_rule CHECK (rule_name <> '' AND rule_version <> ''),
    CONSTRAINT chk_purchase_plan_avg_demand CHECK (avg_daily_demand IS NULL OR avg_daily_demand >= 0),
    CONSTRAINT chk_purchase_plan_cost CHECK (unit_cost IS NULL OR unit_cost >= 0)
);

COMMENT ON TABLE purchase_plan_lines IS
    'One recommendation from the buying engine: the figures that produced it, the rule version, '
    'and what it suggests buying. Immutable once written; the decision about it lives in '
    'purchase_plan_decisions, and a line with no decision row is still "proposed".';

COMMENT ON COLUMN purchase_plan_lines.inputs IS
    'The rest of what the rule was given, verbatim, so a re-derivation can be compared field by '
    'field with what it actually saw. The typed columns beside it are the figures the product '
    'reads; this is the audit trail for the ones it does not.';

CREATE INDEX IF NOT EXISTS idx_purchase_plan_lines_run
    ON purchase_plan_lines (branch_id, run_id, medication_id)
    WHERE NOT is_deleted;

-- The screen reads the newest run for a branch, and the comparison reads a line's own window.
CREATE INDEX IF NOT EXISTS idx_purchase_plan_lines_as_of
    ON purchase_plan_lines (branch_id, as_of DESC)
    WHERE NOT is_deleted;

CREATE TABLE IF NOT EXISTS purchase_plan_decisions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id           UUID NOT NULL REFERENCES branches(id),
    line_id             UUID NOT NULL REFERENCES purchase_plan_lines(id),
    --: accept = the suggested quantity stands; change = a person set a different one;
    --: reject = nothing is bought on this line.
    action              TEXT NOT NULL,
    --: The quantity the rule suggested, copied at decision time. Copied rather than joined so
    --: the pair (suggested, accepted) on this row is self-contained evidence of what changed,
    --: and so the row still says it if the line is ever deleted.
    suggested_qty       NUMERIC(14, 3) NOT NULL,
    --: What will actually be ordered. NULL on a rejection, which buys nothing.
    accepted_qty        NUMERIC(14, 3),
    --: Why. Required on a rejection - "no" with no reason is a decision nobody can review, and
    --: the pharmacist who disagrees with the engine is exactly the person whose reason teaches it
    --: something. Optional on accept and change: agreeing, and correcting a number, are the
    --: ordinary case and must not be turned into paperwork.
    reason              TEXT,

    decided_by          UUID NOT NULL REFERENCES users(id),
    decided_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    is_deleted          BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version        BIGINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by          UUID REFERENCES users(id),
    updated_by          UUID REFERENCES users(id),

    CONSTRAINT chk_purchase_plan_decision_action
        CHECK (action IN ('accept', 'change', 'reject')),
    -- An acceptance that names a different quantity is a change, and a change that names the same
    -- quantity is an acceptance: the two are the same act and must not be recorded as each other,
    -- because the comparison counts how often a person overrode the rule.
    CONSTRAINT chk_purchase_plan_decision_qty CHECK (
        (action = 'accept' AND accepted_qty IS NOT NULL AND accepted_qty = suggested_qty)
        OR (action = 'change' AND accepted_qty IS NOT NULL AND accepted_qty > 0
            AND accepted_qty <> suggested_qty)
        OR (action = 'reject' AND accepted_qty IS NULL)
    ),
    CONSTRAINT chk_purchase_plan_decision_reason CHECK (
        (action <> 'reject') OR (reason IS NOT NULL AND btrim(reason) <> '')
    )
);

COMMENT ON TABLE purchase_plan_decisions IS
    'What a person decided about one recommendation: accept, change (with the quantity they set) '
    'or reject (with the reason). Append-only, one row per line - a second decision is refused, '
    'because a plan that can be re-decided silently is a plan nobody can audit.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_purchase_plan_decision_line
    ON purchase_plan_decisions (line_id)
    WHERE NOT is_deleted;

CREATE INDEX IF NOT EXISTS idx_purchase_plan_decisions_branch
    ON purchase_plan_decisions (branch_id, decided_at)
    WHERE NOT is_deleted;

CREATE TRIGGER trg_purchase_plan_lines_touch BEFORE UPDATE ON purchase_plan_lines
    FOR EACH ROW EXECUTE FUNCTION touch_row();

CREATE TRIGGER trg_purchase_plan_decisions_touch BEFORE UPDATE ON purchase_plan_decisions
    FOR EACH ROW EXECUTE FUNCTION touch_row();
