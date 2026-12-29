-- 20261128000400_ddi_catalog_reviewed.sql
-- يُدرج المكونات النشطة المعتمدة للأزواج السبعة المُراجعة سريريًا ويربطها
-- بالأدوية المصرية في الكتالوج، ويرفع mapping_status إلى 'reviewed'.
--
-- المكونات المدرجة (10 مكونات):
--   bisoprolol (19484), albuterol (435), amoxicillin (723), probenecid (8698),
--   allopurinol (519), warfarin (11289), metformin (6809), topiramate (38404),
--   azithromycin (18631), pantoprazole (40790)
--
-- الربط بالكتالوج المصري (medication_ingredients):
--   Concor      → bisoprolol     | Ventolin → albuterol
--   Augmentin   → amoxicillin    | Glucophage → metformin
--   Topamax     → topiramate     | Zithromax → azithromycin
--   Controloc   → pantoprazole
--   (Warfarin, Allopurinol, Probenecid: تُضاف بمجرد إضافة الكتالوج المصري)

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. إدراج المكونات النشطة
-- ─────────────────────────────────────────────────────────────────────────────
INSERT INTO ddi_ingredients (ingredient_id, rxcui, name, tty, identity_status)
VALUES
    ('ing_rxcui_19484', '19484',  'bisoprolol',    'IN', 'rxnorm_observed'),
    ('ing_rxcui_435',   '435',    'albuterol',      'IN', 'rxnorm_observed'),
    ('ing_rxcui_723',   '723',    'amoxicillin',    'IN', 'rxnorm_observed'),
    ('ing_rxcui_8698',  '8698',   'probenecid',     'IN', 'rxnorm_observed'),
    ('ing_rxcui_519',   '519',    'allopurinol',    'IN', 'rxnorm_observed'),
    ('ing_rxcui_11289', '11289',  'warfarin',       'IN', 'rxnorm_observed'),
    ('ing_rxcui_6809',  '6809',   'metformin',      'IN', 'rxnorm_observed'),
    ('ing_rxcui_38404', '38404',  'topiramate',     'IN', 'rxnorm_observed'),
    ('ing_rxcui_18631', '18631',  'azithromycin',   'IN', 'rxnorm_observed'),
    ('ing_rxcui_40790', '40790',  'pantoprazole',   'IN', 'rxnorm_observed')
ON CONFLICT (ingredient_id) DO UPDATE SET
    rxcui            = EXCLUDED.rxcui,
    name             = EXCLUDED.name,
    tty              = EXCLUDED.tty,
    identity_status  = EXCLUDED.identity_status,
    updated_at       = NOW();

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. ربط كتالوج الأدوية المصرية بالمكونات وإعادة تعيين mapping_status = reviewed
--    استخدام subquery من جدول medications حتى لا يُخزَّن UUID مباشرة في
--    migration (الـ UUID يتغير بين البيئات)
-- ─────────────────────────────────────────────────────────────────────────────
-- ─────────────────────────────────────────────────────────────────────────────
-- REMOVED 2026-12-16: the statement that used to sit here attached ingredients by
-- name and set mapping_status = 'reviewed'.
--
-- It is gone for two reasons, and the second is the serious one.
--
-- It attached nothing. It joined on m.trade_name_ar = v.name_ar, a column the
-- shipped catalogue never fills (catalog/egyptian-medications.jsonl carries
-- medication_id, trade_name_en, ingredient_ids, ingredient_mapping and no Arabic
-- name), and on m.trade_name ILIKE v.name_en, which with no wildcards is
-- whole-string case-insensitive equality against names that carry their strength
-- and pack ("concor 5 mg 30 f.c. tabs"). Zero rows matched, in either arm.
--
-- And it could promote a machine match to a human claim. mapping_status =
-- 'reviewed' is the state a pharmacist's decision produces; a name comparison is
-- not that decision. Any row it did attach would have entered the DDI check
-- carrying a review nobody performed.
--
-- Ingredient identity for the shipped catalogue arrives per record, in
-- ingredient_ids, with its own confidence and status in ingredient_mapping. That
-- is the authoritative path; this migration was a second answer to the same
-- question. The constraint added in 20261216000100 now refuses a 'reviewed' row
-- from any source other than the pharmacist editor, so this class of statement
-- cannot come back here or anywhere else.
-- ─────────────────────────────────────────────────────────────────────────────
