-- 20261223001400_packaging_levels_and_unit_allocation_down.sql
-- Down for the packaging-levels patch. Restores every object the up migration replaced or
-- created, so the schema returns to the state the up found.
--
-- ORDER MATTERS AND IS NOT THE MIRROR OF THE UP: the completeness view is restored BEFORE the
-- allocation table is dropped, because the new view selects from that table and PostgreSQL
-- refuses to drop a table a view depends on. The two objects that are RESTORED rather than
-- dropped (the price mirror sync and the completeness view) are the versions in force before
-- this patch, copied verbatim, so a re-up after a down reproduces the same schema.

DROP TRIGGER IF EXISTS trg_price_version_refuses_allocation ON catalog_price_versions;
DROP FUNCTION IF EXISTS catalog_price_version_refuses_allocation();

DROP TRIGGER IF EXISTS trg_unit_allocation_guard ON medication_unit_allocations;
DROP FUNCTION IF EXISTS medication_unit_allocation_guard();

DROP TRIGGER IF EXISTS trg_packaging_level_guard ON medication_packaging;
DROP FUNCTION IF EXISTS medication_packaging_level_guard();

-- The completeness view loses the price_kind split and returns to counting a verified price
-- for every sellable level.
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
    SELECT mp.medication_id, COUNT(*) AS sellable_levels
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
    SELECT mp.medication_id,
           COUNT(DISTINCT pv.packaging_id) FILTER (
               WHERE pv.superseded_at IS NULL
                 AND pv.branch_id IS NULL
                 AND pv.selling_price > 0
                 AND pv.last_verified_at IS NOT NULL
           ) AS verified_price_packs
    FROM medication_packaging mp
    JOIN catalog_price_versions pv ON pv.packaging_id = mp.id
    WHERE NOT mp.is_deleted AND mp.is_sellable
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
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND COALESCE(ps.barcoded_packs, 0) >= COALESCE(sp.sellable_levels, 0)
    ) AS barcode_complete,
    (
        COALESCE(sp.sellable_levels, 0) > 0
        AND COALESCE(pr.verified_price_packs, 0) >= COALESCE(sp.sellable_levels, 0)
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
            WHERE pi.medication_id = m.id AND NOT pi.is_deleted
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
              AND NOT EXISTS (
                  SELECT 1 FROM catalog_price_versions pv
                  JOIN current_fields f
                    ON f.entity_kind = 'price' AND f.entity_id = pv.id
                       AND f.field = 'selling_price' AND f.value_state = 'verified'
                  WHERE pv.packaging_id = mp.id AND pv.superseded_at IS NULL
              )
        )
    ) AS price_verified
FROM medications m
LEFT JOIN catalog_product_identities i ON i.medication_id = m.id AND NOT i.is_deleted
LEFT JOIN ingredient_state ing ON ing.medication_id = m.id
LEFT JOIN sellable_packs sp ON sp.medication_id = m.id
LEFT JOIN pack_state ps ON ps.medication_id = m.id
LEFT JOIN price_state pr ON pr.medication_id = m.id
WHERE NOT m.is_deleted;
-- The price mirror sync loses the allocation pass it gained.
CREATE OR REPLACE FUNCTION catalog_price_mirror_sync() RETURNS trigger AS $$
BEGIN
    IF NEW.branch_id IS NULL THEN
        UPDATE medication_packaging
        SET selling_price = NEW.selling_price,
            price_source = CASE
                WHEN NEW.price_source IN ('manual', 'import', 'provider') THEN NEW.price_source
                ELSE 'manual'
            END,
            price_updated_at = NOW()
        WHERE id = NEW.packaging_id;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
DROP TABLE IF EXISTS medication_unit_allocations;

DROP INDEX IF EXISTS idx_packaging_derived_from;

ALTER TABLE medication_packaging
    DROP CONSTRAINT IF EXISTS chk_packaging_single_level_reason,
    DROP CONSTRAINT IF EXISTS chk_packaging_content_source,
    DROP CONSTRAINT IF EXISTS chk_packaging_content_positive,
    DROP CONSTRAINT IF EXISTS chk_packaging_derived_shape,
    DROP CONSTRAINT IF EXISTS chk_packaging_price_kind;

ALTER TABLE medication_packaging
    DROP COLUMN IF EXISTS single_level_reason,
    DROP COLUMN IF EXISTS content_source,
    DROP COLUMN IF EXISTS content_in_base_units,
    DROP COLUMN IF EXISTS derived_from_packaging_id,
    DROP COLUMN IF EXISTS price_kind;
