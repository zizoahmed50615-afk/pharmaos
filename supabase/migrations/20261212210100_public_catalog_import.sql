-- 20261212000400_public_catalog_import.sql
-- مدخل الكتالوج الأول من طرف أول: تصدير مخزون صيدلية حقيقية.
--
-- القاعدة الحاكمة (قرار المستخدم، 12 ديسمبر 7:01 مساءً): هذا تصدير مخزون،
-- فيُستورد كبيانات كتالوج مرجعية للصيدلية، **لا كمخزون**. أعمدة الدفعة
-- والصلاحية والكمية لا تدخل هذه الجداول، لأن المخزون شأن آخر ولا يجوز أن
-- يتسرّب إلى ref.*.
--
-- ما يدخل: هوية الصنف كما كتبتها الصيدلية (اسم تجاري إنجليزي وعربي، شركة،
-- تصنيف، طريق، باركود، سعر). هذه حقائق من الطرف الأول، فحقوقها
-- first_party_scan ولا تحتاج موافقة ناشر.

CREATE TABLE public.catalog_import_item (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    import_run_id      UUID         NOT NULL,
    source_id          VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_version    VARCHAR(80)  NOT NULL,
    row_no             INTEGER      NOT NULL,          -- رقم الصف في الملف كما استُورد

    internal_code      VARCHAR(60),
    trade_name_en      TEXT,
    trade_name_ar      TEXT,
    trade_name_norm    TEXT,                            -- تطبيع للمطابقة فقط
    scientific_name_raw TEXT,
    manufacturer       TEXT,
    drug_class         TEXT,
    route              TEXT,
    gtin               VARCHAR(14),
    price_egp          NUMERIC(12, 2),

    -- تصنيف الصف قبل أي مطابقة: الدواء فقط يدخل المطابقة السريرية
    item_kind          VARCHAR(20)  NOT NULL,
    exclusion_reason_ar TEXT,

    -- التركيز والشكل مستخرجان من الاسم التجاري، لتفسير سبب عدم المطابقة
    strength_text      VARCHAR(80),
    form_hint          VARCHAR(40),

    review_status      VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_catalog_import_item_kind CHECK (
        item_kind IN ('drug', 'cosmetic', 'non_product', 'unknown_non_drug')
    ),
    CONSTRAINT chk_catalog_import_item_review CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    ),
    CONSTRAINT chk_catalog_import_item_gtin CHECK (
        gtin IS NULL OR gtin ~ '^[0-9]{8,14}$'
    ),
    CONSTRAINT uq_catalog_import_item_row UNIQUE (source_id, row_no)
);

CREATE INDEX idx_catalog_import_item_kind ON public.catalog_import_item (item_kind);
CREATE INDEX idx_catalog_import_item_norm ON public.catalog_import_item (trade_name_norm);

COMMENT ON TABLE public.catalog_import_item IS
    'كتالوج الصيدلية كما كتبته، بلا أي عمود مخزون. item_kind يحكم من يدخل '
    'المطابقة السريرية: drug فقط.';

-- ربط الصنف بمادة فعالة، مع من أين جاء الربط
CREATE TABLE public.catalog_item_ingredient (
    item_id        UUID         NOT NULL REFERENCES public.catalog_import_item(id) ON DELETE CASCADE,
    ingredient_id  VARCHAR(80)  NOT NULL REFERENCES ref.ingredient(ingredient_id),
    basis          VARCHAR(40)  NOT NULL,
    confidence     NUMERIC(5, 4),
    provenance_ar  TEXT         NOT NULL,
    review_status  VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    dataset_version VARCHAR(80) NOT NULL,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_catalog_item_ingredient PRIMARY KEY (item_id, ingredient_id),
    CONSTRAINT chk_catalog_item_ingredient_basis CHECK (
        basis IN ('scientific_name_exact', 'scientific_name_split',
                  'eda_list', 'gtin_exact', 'name_strength_form', 'manual')
    ),
    CONSTRAINT chk_catalog_item_ingredient_review CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    )
);

CREATE INDEX idx_catalog_item_ingredient_ing
    ON public.catalog_item_ingredient (ingredient_id);

COMMENT ON COLUMN public.catalog_item_ingredient.basis IS
    'scientific_name_exact: الاسم العلمي كما كتبته الصيدلية، مقسومًا إلى مواد. '
    'eda_list: مطابقة رسمية مع قائمة EDA. gtin_exact: باركود مطابق. '
    'name_strength_form: سلّم المطابقة الثاني. manual: تصحيح صيدلي.';
