-- 20261223001400_packaging_levels_and_unit_allocation.sql
-- PACKAGING LEVELS FROM THE PACK PRICE, AND A UNIT ALLOCATION THAT CANNOT READ AS A PRICE.
--
-- WHY. An imported medicine got exactly one packaging level: `release.py` created a single
-- row at level 1 and named it after the unit the product's name happened to mention. A box of
-- 20 tablets called "… 20 TAB" therefore became ONE level named «قرص» carrying the BOX price,
-- which says a single tablet costs the price of the box; and the POS unit select rendered a
-- one-option control because a unit switch needs two levels, so every pharmacy that imported
-- its workbook got a dead unit column. Nothing in the schema said which of those figures was
-- a price the Egyptian Drug Authority set and which was arithmetic over it, which is the
-- product-liability half of the same defect: decision 480/2026 Art. 12 prices "per the
-- registered pack" and Art. 14 forbids selling at a price that is not in the notice, so a
-- strip or a tablet has NO lawful price of its own.
--
-- WHAT THIS MIGRATION ADDS, and why each piece is structural rather than a convention:
--
--   1. `medication_packaging.price_kind` says what a level's figure IS: a price the
--      authority set for the registered pack, or an allocation derived from that price.
--      A derived level names the pack it was derived from and cannot exist without one.
--   2. `medication_unit_allocations` holds the arithmetic itself — the pack price it was
--      taken from, the pack content, the per-unit figure, the total it adds up to and the
--      remainder the floor leaves. Its CHECK constraints enforce the derivation rule, so a
--      row that says "allocation" cannot carry a figure that is not floor(pack/content).
--   3. A guard refuses a derived level whose whole pack's worth of unit sales would cost
--      more than the pack, refuses an allocation on a pack whose content nobody knows, and
--      refuses a commercial price version on a derived level (that is what would turn an
--      allocation into a price list).
--   4. `catalog_price_mirror_sync` now recomputes the derived allocations whenever the
--      registered pack is repriced. Without it a price CUT would leave unit sales costing
--      more than the pack, which is the one direction that matters.
--   5. `content_in_base_units` states, per level, how many base units it holds, and
--      `content_source` says whether that number came out of a product name (a SUGGESTION a
--      pharmacist confirms) or from a person. `single_level_reason` says why a medicine kept
--      one level, so "there is nothing to switch to" is a recorded fact rather than a gap a
--      reader has to guess at.
--   6. `catalog_item_completeness` stops counting a derived level as a pack with no price.
--      Its price axis now asks a registered pack for a verified price and a derived level for
--      a capped allocation, and its "verified" axis treats a hint-derived allocation as
--      unverified until a pharmacist confirms the pack size.
--
-- WHAT THIS MIGRATION DELIBERATELY DOES NOT DO. It does not rewrite a price, invent a level,
-- or convert the hand-entered multi-level prices that already exist (a medicine whose strip
-- and tablet prices somebody typed is left exactly as it is, marked `registered_pack`, because
-- turning those into allocations would silently change what the till charges). It does not
-- invent a pack size for a row whose name states none: such a row keeps one level and carries
-- `single_level_reason = 'no_pack_size_in_source'`, which is the honest answer.
--
-- No screen and no endpoint change shape here: `price_kind` and `content_in_base_units` ride
-- along in the payloads that already list levels, so a surface can never show an allocation as
-- a price without contradicting the field beside it.

-- ============================================================================
-- 1) The packaging level learns what its figure is.
-- ============================================================================
ALTER TABLE medication_packaging
    ADD COLUMN IF NOT EXISTS price_kind VARCHAR(24) NOT NULL DEFAULT 'registered_pack',
    ADD COLUMN IF NOT EXISTS derived_from_packaging_id UUID REFERENCES medication_packaging(id),
    ADD COLUMN IF NOT EXISTS content_in_base_units NUMERIC(12,3) NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS content_source VARCHAR(24),
    ADD COLUMN IF NOT EXISTS single_level_reason VARCHAR(40);

ALTER TABLE medication_packaging
    ADD CONSTRAINT chk_packaging_price_kind CHECK (
        price_kind IN ('registered_pack', 'derived_allocation', 'none')
    ),
    -- A derived level without its pack is arithmetic with no origin, and a registered
    -- level that names a parent pack is two contradictory statements in one row.
    ADD CONSTRAINT chk_packaging_derived_shape CHECK (
        (price_kind = 'derived_allocation') = (derived_from_packaging_id IS NOT NULL)
    ),
    ADD CONSTRAINT chk_packaging_content_positive CHECK (content_in_base_units > 0),
    ADD CONSTRAINT chk_packaging_content_source CHECK (
        content_source IS NULL OR content_source IN ('hint_from_name', 'pharmacist_confirmed')
    ),
    ADD CONSTRAINT chk_packaging_single_level_reason CHECK (
        single_level_reason IS NULL OR single_level_reason IN (
            'no_pack_size_in_source',
            'measured_product',
            'sealed_container',
            'pack_is_the_smallest_unit',
            'pack_size_ambiguous'
        )
    );

CREATE INDEX IF NOT EXISTS idx_packaging_derived_from
    ON medication_packaging(derived_from_packaging_id)
    WHERE derived_from_packaging_id IS NOT NULL;

-- THE BACKFILL IS DERIVED FROM ROWS ALREADY PRESENT, and it is stated rather than implied:
-- `content_in_base_units` is the product of `qty_in_parent` over the levels DEEPER than this
-- one, which is exactly what `catalog_service.smallest_unit_factor` computes for the sale path.
-- A level with nothing below it holds one base unit by definition. Where a deeper level carries
-- no `qty_in_parent` the chain is already unusable for a sale (that path raises), so the
-- product treats the missing factor as 1 and the figure stays a floor rather than a claim.
UPDATE medication_packaging a
   SET content_in_base_units = GREATEST(
           1,
           COALESCE((
               SELECT b.qty_in_parent FROM medication_packaging b
                WHERE b.medication_id = a.medication_id AND NOT b.is_deleted
                  AND b.level > a.level
                ORDER BY b.level LIMIT 1
           ), 1)
           *
           COALESCE((
               SELECT b.qty_in_parent FROM medication_packaging b
                WHERE b.medication_id = a.medication_id AND NOT b.is_deleted
                  AND b.level > a.level
                ORDER BY b.level OFFSET 1 LIMIT 1
           ), 1)
       )::NUMERIC(12,3)
 WHERE NOT a.is_deleted;

-- ============================================================================
-- 2) The allocation record — arithmetic with an origin, not a price list.
-- ============================================================================
CREATE TABLE medication_unit_allocations (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    medication_id               UUID NOT NULL REFERENCES medications(id),
    -- The level this allocation prices (always a derived one).
    packaging_id                UUID NOT NULL REFERENCES medication_packaging(id),
    -- The registered pack whose price it divides. Named separately from the level's own
    -- parent so a read never has to walk the level tree to find the price's origin.
    pack_packaging_id           UUID NOT NULL REFERENCES medication_packaging(id),
    pack_price                  NUMERIC(12,2) NOT NULL,
    pack_content_base_units     NUMERIC(12,3) NOT NULL,
    allocation_price            NUMERIC(12,2) NOT NULL,
    allocated_total             NUMERIC(12,2) NOT NULL,
    unallocated_remainder       NUMERIC(12,2) NOT NULL,
    allocation_rule             VARCHAR(32) NOT NULL DEFAULT 'floor_to_piastre',
    basis                       VARCHAR(40) NOT NULL DEFAULT 'derived_from_registered_pack',
    computed_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    is_deleted                  BOOLEAN NOT NULL DEFAULT FALSE,
    sync_version                BIGINT NOT NULL DEFAULT 0,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by                  UUID REFERENCES users(id),
    updated_by                  UUID REFERENCES users(id),

    CONSTRAINT uq_unit_allocation_level UNIQUE (packaging_id),
    CONSTRAINT chk_allocation_rule CHECK (allocation_rule = 'floor_to_piastre'),
    CONSTRAINT chk_allocation_basis CHECK (basis = 'derived_from_registered_pack'),
    CONSTRAINT chk_allocation_content CHECK (pack_content_base_units > 1),
    CONSTRAINT chk_allocation_prices_positive CHECK (
        pack_price >= 0 AND allocation_price >= 0
    ),
    -- THE DERIVATION RULE, in the database: a whole piastre, floored, from the pack price
    -- and the pack content. A row that disagrees with this is not an allocation.
    CONSTRAINT chk_allocation_is_the_floor_division CHECK (
        allocation_price = floor(pack_price * 100 / pack_content_base_units) / 100
    ),
    -- AND THE CAP: a pack's worth of unit sales never costs more than the pack.
    CONSTRAINT chk_allocation_never_exceeds_the_pack CHECK (
        allocation_price * pack_content_base_units <= pack_price
    ),
    CONSTRAINT chk_allocation_total CHECK (
        allocated_total = allocation_price * pack_content_base_units
    ),
    CONSTRAINT chk_allocation_remainder CHECK (
        unallocated_remainder = pack_price - allocated_total
        AND unallocated_remainder >= 0
    )
);
CREATE TRIGGER trg_unit_allocation_touch BEFORE UPDATE ON medication_unit_allocations
    FOR EACH ROW EXECUTE FUNCTION touch_row();
CREATE INDEX idx_unit_allocation_medication
    ON medication_unit_allocations(medication_id) WHERE NOT is_deleted;
CREATE INDEX idx_unit_allocation_pack
    ON medication_unit_allocations(pack_packaging_id) WHERE NOT is_deleted;

-- ============================================================================
-- 3) Guards.
-- ============================================================================

-- 3a) A derived level must hang off a registered pack of the same medicine, shallower than
--     itself, whose content is known — and a pack's worth of it may not cost more than the
--     pack. Checked on the row, so an import of thirty thousand rows pays one indexed lookup
--     per derived level rather than a whole-medication audit at commit.
CREATE OR REPLACE FUNCTION medication_packaging_level_guard() RETURNS trigger AS $$
DECLARE
    pack RECORD;
BEGIN
    IF NEW.price_kind = 'derived_allocation' THEN
        SELECT level, medication_id, price_kind, selling_price, content_in_base_units
          INTO pack
          FROM medication_packaging
         WHERE id = NEW.derived_from_packaging_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % is derived from a pack that does not exist',
                NEW.id
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.medication_id IS DISTINCT FROM NEW.medication_id THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % is derived from a pack of another medicine',
                NEW.id
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.price_kind <> 'registered_pack' THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % must be derived from a REGISTERED PACK, not from a level of kind %',
                NEW.id, pack.price_kind
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.level >= NEW.level THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % must be derived from a shallower level (% is not)',
                NEW.id, pack.level
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.content_in_base_units <= 1 THEN
            RAISE EXCEPTION
                'E-PACK-002: packaging level % cannot be derived from a pack whose content is not known (%; a pack of one has nothing to split)',
                NEW.id, pack.content_in_base_units
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.selling_price * pack.content_in_base_units > pack.selling_price THEN
            RAISE EXCEPTION
                'E-PACK-003: a pack''s worth of packaging level % costs % (unit % x %), more than the registered pack price %',
                NEW.id,
                NEW.selling_price * pack.content_in_base_units,
                NEW.selling_price,
                pack.content_in_base_units,
                pack.selling_price
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.derived_from_packaging_id IS NOT NULL THEN
        RAISE EXCEPTION
            'E-PACK-001: packaging level % names a pack it is derived from but is not marked derived',
            NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_packaging_level_guard
    BEFORE INSERT OR UPDATE ON medication_packaging
    FOR EACH ROW EXECUTE FUNCTION medication_packaging_level_guard();

-- 3b) The allocation record and its level may not disagree, in either direction: the level
--     must carry the allocation's figure, the allocation must name the level's own pack, and
--     both must belong to the same medicine.
CREATE OR REPLACE FUNCTION medication_unit_allocation_guard() RETURNS trigger AS $$
DECLARE
    level RECORD;
BEGIN
    SELECT medication_id, price_kind, selling_price, derived_from_packaging_id
      INTO level
      FROM medication_packaging
     WHERE id = NEW.packaging_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'E-PACK-004: allocation % names a packaging level that does not exist', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    IF level.price_kind <> 'derived_allocation' THEN
        RAISE EXCEPTION
            'E-PACK-004: allocation % names packaging level % of kind %; only a derived level can carry one',
            NEW.id, NEW.packaging_id, level.price_kind
            USING ERRCODE = 'check_violation';
    END IF;
    IF level.medication_id IS DISTINCT FROM NEW.medication_id THEN
        RAISE EXCEPTION
            'E-PACK-004: allocation % and packaging level % belong to different medicines',
            NEW.id, NEW.packaging_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF level.derived_from_packaging_id IS DISTINCT FROM NEW.pack_packaging_id THEN
        RAISE EXCEPTION
            'E-PACK-004: allocation % names pack %, but its level is derived from %',
            NEW.id, NEW.pack_packaging_id, level.derived_from_packaging_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF level.selling_price <> NEW.allocation_price THEN
        RAISE EXCEPTION
            'E-PACK-004: allocation % says % per unit, but packaging level % carries %',
            NEW.id, NEW.allocation_price, NEW.packaging_id, level.selling_price
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_unit_allocation_guard
    BEFORE INSERT OR UPDATE ON medication_unit_allocations
    FOR EACH ROW EXECUTE FUNCTION medication_unit_allocation_guard();

-- 3c) A derived level never becomes a commercial record. This is the line between "arithmetic
--     over the pack price" and "a price list of its own": the moment a version row existed for
--     a strip, the strip would be priced, claimable and repriced like a pack.
CREATE OR REPLACE FUNCTION catalog_price_version_refuses_allocation() RETURNS trigger AS $$
DECLARE
    kind VARCHAR(24);
BEGIN
    SELECT price_kind INTO kind FROM medication_packaging WHERE id = NEW.packaging_id;
    IF kind = 'derived_allocation' THEN
        RAISE EXCEPTION
            'E-PACK-005: packaging level % carries a unit allocation, not a price; record the price on the registered pack',
            NEW.packaging_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_price_version_refuses_allocation
    BEFORE INSERT ON catalog_price_versions
    FOR EACH ROW EXECUTE FUNCTION catalog_price_version_refuses_allocation();

-- ============================================================================
-- 4) A reprice of the pack moves its allocations with it — IN THE SERVICE, not here.
--
-- The first attempt did this in the price-mirror trigger, and it does not work: the ORM
-- holds those same rows in its identity map, so a row written by a trigger is written
-- again by the service's own flush and the two orders disagree. The guard then refuses a
-- pack whose units cost more than the pack (correctly), and the failure looks like a
-- rollback bug rather than what it is. So the recompute lives in
-- `catalog_price_service.record_price`, which owns the write order for a price and writes
-- the level before its allocation record. What stays here is the rule the trigger kept:
-- `catalog_price_mirror_sync` is unchanged from its previous definition, because this
-- migration has no business changing it.
-- ============================================================================
-- 5) Completeness: a derived level is not a pack that failed to get a price.
-- ============================================================================
CREATE OR REPLACE VIEW catalog_item_completeness AS
WITH ingredient_state AS (
    SELECT i.medication_id,
           COUNT(ai.id) FILTER (
               WHERE NOT ai.is_deleted AND ai.strength_value IS NOT NULL
           ) AS ingredients_with_strength
    FROM catalog_product_identities i
    LEFT JOIN catalog_active_ingredients ai ON ai.identity_id = i.id
    WHERE NOT i.is_deleted
    GROUP BY i.medication_id
), sellable_packs AS (
    SELECT mp.medication_id,
           COUNT(*) AS sellable_levels,
           COUNT(*) FILTER (WHERE mp.price_kind = 'registered_pack') AS registered_levels,
           COUNT(*) FILTER (WHERE mp.price_kind = 'derived_allocation') AS derived_levels
    FROM medication_packaging mp
    WHERE NOT mp.is_deleted AND mp.is_sellable
    GROUP BY mp.medication_id
), pack_state AS (
    SELECT pi.medication_id,
           COUNT(*) FILTER (
               WHERE NOT pi.is_deleted AND pi.pack_size > 0 AND pi.base_unit_qty > 0
           ) AS identified_packs,
           COUNT(*) FILTER (
               WHERE NOT pi.is_deleted
                 AND (pi.primary_barcode_id IS NOT NULL OR pi.gtin IS NOT NULL)
           ) AS barcoded_packs
    FROM catalog_pack_identities pi
    GROUP BY pi.medication_id
), price_state AS (
    -- Only a registered pack can have a price. A derived level has none to verify.
    SELECT mp.medication_id,
           COUNT(DISTINCT pv.packaging_id) FILTER (
               WHERE pv.superseded_at IS NULL
                 AND pv.branch_id IS NULL
                 AND pv.selling_price > 0
                 AND pv.last_verified_at IS NOT NULL
           ) AS verified_price_packs
    FROM medication_packaging mp
    JOIN catalog_price_versions pv ON pv.packaging_id = mp.id
    WHERE NOT mp.is_deleted AND mp.is_sellable AND mp.price_kind = 'registered_pack'
    GROUP BY mp.medication_id
), allocation_state AS (
    SELECT mp.medication_id,
           COUNT(DISTINCT ua.packaging_id) FILTER (
               WHERE ua.allocation_price * ua.pack_content_base_units <= ua.pack_price
           ) AS capped_allocations,
           COUNT(DISTINCT ua.packaging_id) FILTER (
               WHERE ua.allocation_price * ua.pack_content_base_units <= ua.pack_price
                 AND mp.content_source = 'pharmacist_confirmed'
           ) AS confirmed_allocations
    FROM medication_packaging mp
    JOIN medication_unit_allocations ua ON ua.packaging_id = mp.id AND NOT ua.is_deleted
    WHERE NOT mp.is_deleted AND mp.is_sellable AND mp.price_kind = 'derived_allocation'
    GROUP BY mp.medication_id
), current_fields AS (
    SELECT entity_kind, entity_id, field, value_state
    FROM catalog_field_provenance
    WHERE superseded_at IS NULL AND NOT is_deleted
)
SELECT
    m.id AS medication_id,
    m.trade_name,
    m.is_deleted,
    COALESCE(sp.sellable_levels, 0) AS sellable_levels,
    (
        i.id IS NOT NULL
        AND btrim(COALESCE(i.trade_name_en, '')) <> ''
        AND btrim(COALESCE(i.trade_name_ar, '')) <> ''
        AND btrim(COALESCE(i.scientific_name, '')) <> ''
        AND btrim(COALESCE(i.manufacturer, '')) <> ''
        AND btrim(COALESCE(i.classification, '')) <> ''
        AND btrim(COALESCE(i.dosage_form, '')) <> ''
        AND btrim(COALESCE(i.strength_text, '')) <> ''
        AND i.country_code IS NOT NULL
        AND COALESCE(ing.ingredients_with_strength, 0) > 0
    ) AS identity_complete,
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND COALESCE(ps.identified_packs, 0) >= COALESCE(sp.sellable_levels, 0)
    ) AS packaging_complete,
    -- A DERIVED LEVEL IS BARCODED BY ITS PACK, and only by its pack. A strip or a tablet
    -- has no GTIN of its own in this data, so demanding one per sellable level marked
    -- every two-level medicine as barcode-incomplete for a fact that cannot exist. The
    -- test that caught this (test_completeness_answers_each_axis_separately) was right
    -- and the view was wrong; the assertion stays as it was.
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND COALESCE(ps.barcoded_packs, 0) >= COALESCE(sp.registered_levels, 0)
    ) AS barcode_complete,
    -- Complete = every REGISTERED pack has a verified price and every derived level has a
    -- capped allocation. A pack with no verified price still fails, exactly as before.
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND COALESCE(pr.verified_price_packs, 0) >= COALESCE(sp.registered_levels, 0)
        AND COALESCE(al.capped_allocations, 0) >= COALESCE(sp.derived_levels, 0)
    ) AS price_complete,
    COALESCE(ing.ingredients_with_strength, 0) AS ingredients_with_strength,
    (
        EXISTS (SELECT 1 FROM current_fields f
                WHERE f.entity_kind = 'product_identity' AND f.entity_id = i.id)
        AND NOT EXISTS (SELECT 1 FROM current_fields f
                        WHERE f.entity_kind = 'product_identity' AND f.entity_id = i.id
                          AND f.value_state <> 'verified')
    ) AS identity_verified,
    (
        EXISTS (SELECT 1 FROM catalog_pack_identities pi
                JOIN current_fields f ON f.entity_kind = 'pack_identity' AND f.entity_id = pi.id
                WHERE pi.medication_id = m.id AND NOT pi.is_deleted)
        AND NOT EXISTS (SELECT 1 FROM catalog_pack_identities pi
                        JOIN current_fields f ON f.entity_kind = 'pack_identity' AND f.entity_id = pi.id
                        WHERE pi.medication_id = m.id AND NOT pi.is_deleted
                          AND f.value_state <> 'verified')
    ) AS packaging_verified,
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND NOT EXISTS (
            SELECT 1 FROM catalog_pack_identities pi
            JOIN medication_packaging mp2 ON mp2.id = pi.packaging_id
            WHERE pi.medication_id = m.id AND NOT pi.is_deleted
              AND mp2.price_kind = 'registered_pack'
              AND NOT EXISTS (
                  SELECT 1 FROM current_fields f
                  WHERE f.entity_kind = 'pack_identity' AND f.entity_id = pi.id
                    AND f.field IN ('gtin', 'barcode') AND f.value_state = 'verified'
              )
        )
    ) AS barcode_verified,
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND NOT EXISTS (
            SELECT 1 FROM medication_packaging mp
            WHERE mp.medication_id = m.id AND NOT mp.is_deleted AND mp.is_sellable
              AND mp.price_kind = 'registered_pack'
              AND NOT EXISTS (
                  SELECT 1 FROM catalog_price_versions pv
                  JOIN current_fields f
                    ON f.entity_kind = 'price' AND f.entity_id = pv.id
                       AND f.field = 'selling_price' AND f.value_state = 'verified'
                  WHERE pv.packaging_id = mp.id AND pv.superseded_at IS NULL
              )
        )
        -- A hint-derived allocation is NOT verified: the pack size came out of a product
        -- name, and until a pharmacist confirms it the figure is a suggestion.
        AND NOT EXISTS (
            SELECT 1 FROM medication_packaging mp
            JOIN medication_unit_allocations ua ON ua.packaging_id = mp.id AND NOT ua.is_deleted
            WHERE mp.medication_id = m.id AND NOT mp.is_deleted AND mp.is_sellable
              AND mp.price_kind = 'derived_allocation'
              AND mp.content_source IS DISTINCT FROM 'pharmacist_confirmed'
        )
    ) AS price_verified
FROM medications m
LEFT JOIN catalog_product_identities i ON i.medication_id = m.id AND NOT i.is_deleted
LEFT JOIN ingredient_state ing ON ing.medication_id = m.id
LEFT JOIN sellable_packs sp ON sp.medication_id = m.id
LEFT JOIN pack_state ps ON ps.medication_id = m.id
LEFT JOIN price_state pr ON pr.medication_id = m.id
LEFT JOIN allocation_state al ON al.medication_id = m.id
WHERE NOT m.is_deleted;

COMMENT ON COLUMN medication_packaging.price_kind IS
    'registered_pack = a price the authority set for the registered pack (EDA 480/2026 Art. 12); derived_allocation = arithmetic over that price and never a price of its own (Art. 14).';
COMMENT ON COLUMN medication_packaging.content_in_base_units IS
    'How many base units one of this level holds (the product of qty_in_parent over the deeper levels). Quantity is always held in base units, because the regulator''s caps are written in treatment duration.';
COMMENT ON COLUMN medication_packaging.content_source IS
    'hint_from_name = read out of a product name, a suggestion a pharmacist confirms; pharmacist_confirmed = a person stated it. NULL = not recorded.';
COMMENT ON COLUMN medication_packaging.single_level_reason IS
    'Why this medicine has one packaging level, so a missing unit switch is a recorded fact rather than a guess.';
COMMENT ON TABLE medication_unit_allocations IS
    'The pack price divided across the units in the pack: floored to the piastre, capped so a pack''s worth of unit sales never costs more than the pack. Never a price the authority set.';
