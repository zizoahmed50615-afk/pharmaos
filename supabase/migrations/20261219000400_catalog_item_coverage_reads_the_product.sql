-- The coverage view reads the product record, not only the catalog identity record.
--
-- WHY. `catalog_product_identities` is the drug definition as a master-data row, and the
-- catalogue screen renders the product record (`medications`). In this product both paths
-- exist and nothing populates the identity row for a product created by hand or by the
-- workbook import: the import writes trade_name, trade_name_ar, scientific_name,
-- manufacturer, drug_class, dosage_form and strength onto `medications` and no identity row.
--
-- The consequence was a screen contradicting itself: the list showed
-- «الشركة المصنعة: مصر للمستحضرات الطبية» and «المادة الفعالة: Amoxicillin» for a product,
-- while the coverage tab counted that same manufacturer as missing on all 47 products and the
-- product's own panel said «لم يسجّله أحد». The count was true about the master-data table and
-- false about the product the pharmacist is looking at, and it did not say which.
--
-- WHAT CHANGES. Each identity field is present when EITHER record holds a value, and the
-- ingredient axis counts the product's scientific name as an active ingredient recorded,
-- because that is the field the catalogue prints under «المادة الفعالة». `country_code` has no
-- product-record column, so it stays identity-only and stays honestly missing.
--
-- The identity record is joined LATERALLY with LIMIT 1: the previous version joined every
-- identity row for a medication, so two identity rows would have produced two coverage rows
-- for one product and doubled its weight in every count.

CREATE OR REPLACE VIEW catalog_item_coverage AS
WITH identity_fields AS (
    SELECT
        m.id AS medication_id,
        btrim(COALESCE(m.trade_name, '')) <> ''      OR btrim(COALESCE(i.trade_name_en, '')) <> ''   AS has_trade_name_en,
        btrim(COALESCE(m.trade_name_ar, '')) <> ''   OR btrim(COALESCE(i.trade_name_ar, '')) <> ''    AS has_trade_name_ar,
        btrim(COALESCE(m.scientific_name, '')) <> '' OR btrim(COALESCE(i.scientific_name, '')) <> ''  AS has_scientific_name,
        btrim(COALESCE(m.manufacturer, '')) <> ''    OR btrim(COALESCE(i.manufacturer, '')) <> ''     AS has_manufacturer,
        btrim(COALESCE(m.drug_class, '')) <> ''      OR btrim(COALESCE(i.classification, '')) <> ''   AS has_classification,
        btrim(COALESCE(m.dosage_form, '')) <> ''     OR btrim(COALESCE(i.dosage_form, '')) <> ''      AS has_dosage_form,
        btrim(COALESCE(m.strength, '')) <> ''        OR btrim(COALESCE(i.strength_text, '')) <> ''    AS has_strength,
        i.country_code IS NOT NULL                                                                   AS has_country_code
    FROM medications m
    LEFT JOIN LATERAL (
        SELECT p.trade_name_en, p.trade_name_ar, p.scientific_name, p.manufacturer,
               p.classification, p.dosage_form, p.strength_text, p.country_code
        FROM catalog_product_identities p
        WHERE p.medication_id = m.id AND NOT p.is_deleted
        ORDER BY p.identity_version DESC, p.created_at DESC NULLS LAST
        LIMIT 1
    ) i ON TRUE
    WHERE NOT m.is_deleted
), ingredient_state AS (
    SELECT m.id AS medication_id,
           (SELECT count(*) FROM catalog_active_ingredients ai
             WHERE ai.identity_id IN (SELECT p.id FROM catalog_product_identities p
                                       WHERE p.medication_id = m.id AND NOT p.is_deleted)
               AND NOT ai.is_deleted)
           + CASE WHEN btrim(COALESCE(m.scientific_name, '')) <> '' THEN 1 ELSE 0 END AS ingredient_count
    FROM medications m
    WHERE NOT m.is_deleted
), pack_state AS (
    SELECT mp.medication_id,
           count(*) AS sellable_levels,
           count(*) FILTER (WHERE mp.selling_price > 0) AS priced_levels
    FROM medication_packaging mp
    WHERE NOT mp.is_deleted AND mp.is_sellable
    GROUP BY mp.medication_id
), barcode_state AS (
    SELECT medication_id, count(*) AS barcodes
    FROM (
        SELECT mb.medication_id FROM medication_barcodes mb WHERE NOT mb.is_deleted
        UNION ALL
        SELECT pi.medication_id
        FROM catalog_pack_identities pi
        WHERE NOT pi.is_deleted
          AND (pi.gtin IS NOT NULL OR pi.primary_barcode_id IS NOT NULL)
    ) found
    GROUP BY medication_id
), flags AS (
    SELECT
        m.id AS medication_id,
        m.trade_name,
        m.trade_name_ar,
        COALESCE(f.has_trade_name_en, FALSE)  AS has_trade_name_en,
        COALESCE(f.has_trade_name_ar, FALSE)  AS has_trade_name_ar,
        COALESCE(f.has_scientific_name, FALSE) AS has_scientific_name,
        COALESCE(f.has_manufacturer, FALSE)   AS has_manufacturer,
        COALESCE(f.has_classification, FALSE) AS has_classification,
        COALESCE(f.has_dosage_form, FALSE)    AS has_dosage_form,
        COALESCE(f.has_strength, FALSE)       AS has_strength,
        COALESCE(f.has_country_code, FALSE)   AS has_country_code,
        COALESCE(g.ingredient_count, 0)       AS ingredient_count,
        COALESCE(p.sellable_levels, 0)        AS sellable_levels,
        COALESCE(p.priced_levels, 0)          AS priced_levels,
        COALESCE(b.barcodes, 0)               AS barcodes,
        COALESCE(c.identity_verified, FALSE)  AS identity_verified,
        COALESCE(c.barcode_verified, FALSE)   AS barcode_verified,
        COALESCE(c.price_verified, FALSE)     AS price_verified
    FROM medications m
    LEFT JOIN identity_fields f ON f.medication_id = m.id
    LEFT JOIN ingredient_state g ON g.medication_id = m.id
    LEFT JOIN pack_state p ON p.medication_id = m.id
    LEFT JOIN barcode_state b ON b.medication_id = m.id
    LEFT JOIN catalog_item_completeness c ON c.medication_id = m.id
    WHERE NOT m.is_deleted
)
SELECT
    medication_id,
    trade_name,
    trade_name_ar,
    sellable_levels,
    (
        has_trade_name_en AND has_trade_name_ar AND has_scientific_name
        AND has_manufacturer AND has_classification AND has_dosage_form
        AND has_strength AND has_country_code
    ) AS identity_present,
    (ingredient_count > 0) AS ingredient_present,
    (barcodes > 0)         AS barcode_present,
    (priced_levels > 0)    AS price_present,
    (sellable_levels > 0)  AS packaging_present,
    (sellable_levels > 0 AND priced_levels > 0) AS saleable,
    array_remove(
        ARRAY[
            CASE WHEN NOT has_trade_name_en  THEN 'identity.trade_name_en'  END,
            CASE WHEN NOT has_trade_name_ar  THEN 'identity.trade_name_ar'  END,
            CASE WHEN NOT has_scientific_name THEN 'identity.scientific_name' END,
            CASE WHEN NOT has_manufacturer   THEN 'identity.manufacturer'   END,
            CASE WHEN NOT has_classification THEN 'identity.classification' END,
            CASE WHEN NOT has_dosage_form    THEN 'identity.dosage_form'    END,
            CASE WHEN NOT has_strength       THEN 'identity.strength'       END,
            CASE WHEN NOT has_country_code   THEN 'identity.country_code'   END,
            CASE WHEN ingredient_count = 0   THEN 'ingredient'              END,
            CASE WHEN barcodes = 0           THEN 'barcode'                 END,
            CASE WHEN priced_levels = 0      THEN 'price'                   END,
            CASE WHEN sellable_levels = 0    THEN 'packaging'               END
        ],
        NULL
    ) AS missing,
    identity_verified,
    barcode_verified,
    price_verified
FROM flags;

COMMENT ON VIEW catalog_item_coverage IS
    'Per product: which definition fields, an active ingredient, a real barcode and a '
    'price are present, and whether the item can be sold today (sellable pack + positive '
    'price). A definition field is present when the product record or its catalog identity '
    'row holds a value, so a count of products missing a field agrees with the fields the '
    'catalogue screen prints. `missing` carries stable codes for the gaps so the screen '
    'translates them.';
