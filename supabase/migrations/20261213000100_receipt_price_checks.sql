-- 20261213000100_receipt_price_checks.sql
-- Goods-receipt price check: what a batch cost, what its pack sells for, the
-- margin those two imply, and how the selling price compares with the approved
-- public price on file and with the public price printed on the supplier's
-- invoice.
--
-- Why this table exists
--   The pharmacy's workbook has no cost data (purchase_price there is a copy of
--   the selling price), so the ONLY moment a real unit cost enters the product is
--   goods receipt. medication_batches.purchase_price already stores that cost and
--   invoice_items.unit_cost already freezes it per sale line, so profit reports
--   are correct after the sale. What was missing is the receipt-time record: what
--   the operator saw when the goods arrived, and whether the price he is about to
--   sell at matches the approved public price.
--
-- What this table is NOT
--   It never changes a price. A gap is recorded and surfaced; the operator
--   decides. Nothing here writes back to catalog_price_versions or to
--   medication_packaging.
--
-- Two verdict directions that must not be confused
--   'above_approved' means the selling price is above the approved public price.
--   In Egypt that is a legal exposure, not a commercial preference, so it is a
--   distinct value and a report can count those separately. 'below_approved' is
--   the pharmacy's own margin decision and is a plain warning.
--
-- Evidence, so append-only: the money and verdict columns are immutable once
-- written (guard below), the same rule catalog_batch_rows applies to a source
-- payload. A correction is a new row for a new batch, never an edit.

CREATE TABLE receipt_price_checks (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_id                UUID NOT NULL REFERENCES branches(id),
    medication_id            UUID NOT NULL REFERENCES medications(id),
    packaging_id             UUID NOT NULL REFERENCES medication_packaging(id),
    batch_id                 UUID NOT NULL REFERENCES medication_batches(id),
    supplier_id              UUID REFERENCES suppliers(id),
    purchase_order_id        UUID REFERENCES purchase_orders(id),

    -- Cost is stored per SMALLEST unit (the unit medication_batches keeps) and
    -- the factor converts it to one sale unit, so margin never mixes units.
    unit_cost                NUMERIC(14, 4) NOT NULL,
    pack_factor              NUMERIC(12, 3) NOT NULL,
    cost_per_sale_unit       NUMERIC(14, 4) NOT NULL,
    selling_price            NUMERIC(12, 2) NOT NULL,
    -- NULL only when selling_price is 0 (no margin is defined against zero).
    margin_percent           NUMERIC(9, 3),

    -- The approved public price on file at the moment of receipt, and the version
    -- it came from, so the comparison can be re-derived from this row alone.
    public_price_on_file     NUMERIC(12, 2),
    public_price_version_id  UUID REFERENCES catalog_price_versions(id),
    previous_public_price    NUMERIC(12, 2),
    move_ratio               NUMERIC(12, 6),
    -- The public price printed on the supplier's invoice, when the operator
    -- entered it. Optional on purpose: a forced field gets guessed, and a guess
    -- becomes evidence.
    public_price_observed    NUMERIC(12, 2),
    gap_egp                  NUMERIC(12, 2),

    -- Corroboration on the receipt side is one test: exact to the piastre.
    -- There is deliberately NO move guard here. On the catalogue side the guard
    -- exists because the only witness is the dataset's own history, so agreeing
    -- with the previous price proves the history is real and says nothing about
    -- the current value. A receipt is a current, independent, human observation
    -- from a distributor invoice: it does not echo the previous price, there is
    -- no hole to close, and a guard would only block the majority of the
    -- catalogue, whose approved prices are stable.
    exact_match              BOOLEAN,
    corroborated             BOOLEAN NOT NULL DEFAULT FALSE,

    verdict                  VARCHAR(20) NOT NULL,
    -- Which price the verdict was measured against: the catalogue's open public
    -- price ('file'), or the price printed on the invoice when the catalogue has
    -- none ('observed'). Never inferred at read time, so a report can say which.
    verdict_basis            VARCHAR(10) NOT NULL,
    corroboration            VARCHAR(20) NOT NULL,

    is_deleted               BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version             BIGINT NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by               UUID REFERENCES users(id),
    updated_by               UUID REFERENCES users(id),

    CONSTRAINT uq_receipt_price_check_batch UNIQUE (batch_id),
    CONSTRAINT chk_receipt_price_verdict CHECK (
        verdict IN ('match', 'above_approved', 'below_approved', 'no_public_price')
    ),
    CONSTRAINT chk_receipt_price_corroboration CHECK (
        corroboration IN ('confirms', 'contradicts', 'first_observation', 'none')
    ),
    CONSTRAINT chk_receipt_price_verdict_basis CHECK (
        verdict_basis IN ('file', 'observed', 'none')
    ),
    CONSTRAINT chk_receipt_price_amounts CHECK (
        unit_cost >= 0 AND pack_factor > 0 AND cost_per_sale_unit >= 0
        AND selling_price >= 0
        AND (public_price_on_file IS NULL OR public_price_on_file >= 0)
        AND (previous_public_price IS NULL OR previous_public_price >= 0)
        AND (public_price_observed IS NULL OR public_price_observed >= 0)
    ),
    CONSTRAINT chk_receipt_price_margin CHECK (
        margin_percent IS NULL OR (margin_percent > -100000 AND margin_percent < 100000)
    ),
    -- The rule, encoded where it cannot be forgotten: a row cannot claim
    -- corroboration without an exact match to the approved price.
    CONSTRAINT chk_receipt_price_corroborated CHECK (
        NOT corroborated OR COALESCE(exact_match, FALSE)
    )
);

CREATE TRIGGER trg_receipt_price_checks_touch BEFORE UPDATE ON receipt_price_checks
    FOR EACH ROW EXECUTE FUNCTION touch_row();

-- The receipt is written once; a later edit would rewrite what the operator saw.
CREATE OR REPLACE FUNCTION receipt_price_check_guard() RETURNS trigger AS $$
BEGIN
    IF NEW.batch_id <> OLD.batch_id
       OR NEW.packaging_id <> OLD.packaging_id
       OR NEW.medication_id <> OLD.medication_id
       OR NEW.unit_cost IS DISTINCT FROM OLD.unit_cost
       OR NEW.pack_factor IS DISTINCT FROM OLD.pack_factor
       OR NEW.cost_per_sale_unit IS DISTINCT FROM OLD.cost_per_sale_unit
       OR NEW.selling_price IS DISTINCT FROM OLD.selling_price
       OR NEW.margin_percent IS DISTINCT FROM OLD.margin_percent
       OR NEW.public_price_on_file IS DISTINCT FROM OLD.public_price_on_file
       OR NEW.public_price_observed IS DISTINCT FROM OLD.public_price_observed
       OR NEW.verdict IS DISTINCT FROM OLD.verdict
       OR NEW.verdict_basis IS DISTINCT FROM OLD.verdict_basis
       OR NEW.corroboration IS DISTINCT FROM OLD.corroboration
       OR NEW.corroborated IS DISTINCT FROM OLD.corroborated THEN
        RAISE EXCEPTION
            'receipt_price_checks: the receipt evidence is immutable (batch %)',
            OLD.batch_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_receipt_price_checks_immutable
    BEFORE UPDATE ON receipt_price_checks
    FOR EACH ROW EXECUTE FUNCTION receipt_price_check_guard();

-- The two questions the product asks of this table: "what did we receive at this
-- price" (pack) and "where are the gaps" (branch, verdict).
CREATE INDEX idx_receipt_price_pack ON receipt_price_checks (packaging_id, created_at DESC);
CREATE INDEX idx_receipt_price_med ON receipt_price_checks (medication_id, branch_id);
CREATE INDEX idx_receipt_price_gaps ON receipt_price_checks (branch_id, verdict, created_at DESC)
    WHERE NOT is_deleted AND verdict IN ('above_approved', 'below_approved');
CREATE INDEX idx_receipt_price_supplier ON receipt_price_checks (supplier_id, created_at DESC)
    WHERE supplier_id IS NOT NULL;

COMMENT ON TABLE receipt_price_checks IS
    'One immutable row per received batch: unit cost, selling price, margin and the '
    'comparison with the approved public price. Records a gap, never adjusts a price.';

-- ============================================================================
-- The receipt as a second witness.
--
-- The catalogue confirms a price with two independent witnesses. A supplier
-- invoice is a second witness of a different kind: it comes from the distributor,
-- not from the catalogue. This view answers, per pack, how many independent
-- witnesses agree with the public price on file and how many contradict it.
-- Read-only by design: the catalogue pass reads it on its next run and moves a
-- single-source row to corroborated there; nothing here writes into the
-- catalogue's own state machine.
-- ============================================================================
CREATE OR REPLACE VIEW pack_price_witness AS
WITH packs AS (
    SELECT DISTINCT packaging_id
    FROM catalog_price_versions
    WHERE public_price IS NOT NULL AND branch_id IS NULL AND NOT is_deleted
    UNION
    SELECT DISTINCT packaging_id
    FROM receipt_price_checks
    WHERE public_price_observed IS NOT NULL AND NOT is_deleted
),
open_public AS (
    SELECT DISTINCT ON (v.packaging_id)
           v.packaging_id, v.public_price, v.id AS price_version_id
    FROM catalog_price_versions v
    WHERE v.branch_id IS NULL AND v.superseded_at IS NULL AND NOT v.is_deleted
    ORDER BY v.packaging_id, v.version_no DESC
)
SELECT
    p.packaging_id,
    op.public_price                                    AS public_price_on_file,
    op.price_version_id,
    -- The catalogue is ONE source, however many versions its history holds: a
    -- new version is the same source restating itself, not a second witness.
    (op.public_price IS NOT NULL)                      AS catalog_has_price,
    count(c.id) FILTER (WHERE c.public_price_observed IS NOT NULL)
                                                       AS receipt_witnesses,
    count(DISTINCT c.supplier_id) FILTER (WHERE c.public_price_observed IS NOT NULL)
                                                       AS distinct_suppliers,
    count(c.id) FILTER (WHERE c.corroboration = 'confirms')     AS confirming_receipts,
    count(c.id) FILTER (WHERE c.corroboration = 'contradicts')  AS contradicting_receipts,
    max(c.created_at) FILTER (WHERE c.public_price_observed IS NOT NULL)
                                                       AS last_witness_at,
    -- What a catalogue pass cares about: a price on file with no second witness
    -- until a receipt agreed with it under the v5 pair.
    (
        (op.public_price IS NOT NULL)
        AND count(c.id) FILTER (WHERE c.corroborated) > 0
    )                                                  AS corroborated_by_receipt
FROM packs p
LEFT JOIN open_public op ON op.packaging_id = p.packaging_id
LEFT JOIN receipt_price_checks c
       ON c.packaging_id = p.packaging_id AND NOT c.is_deleted
GROUP BY p.packaging_id, op.public_price, op.price_version_id;

COMMENT ON VIEW pack_price_witness IS
    'Per pack: independent witnesses of the public price (catalogue records and '
    'receipts grouped by supplier) and whether a receipt corroborates a '
    'single-source catalogue row under the v5 rule. Read-only.';
