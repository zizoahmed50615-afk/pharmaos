-- 20261212002300_ref_schema.sql
-- M1: هيكل مخطط المرجع الدوائي (schema `ref`).
--
-- الشكل فقط: لا بيانات، ولا تعبئة راجعة، ولا خط تحديث. الهجرة القادمة تحمل
-- الأدوات، وهذه تحمل القاعدة التي تُفرض آليًا على كل صف مرجعي.
--
-- لماذا مخطط منفصل:
--   * الطبقة المرجعية تُستبدل بالكامل مع كل إصدار، فتُبنى داخل معاملة واحدة
--     (DELETE من ref.* ثم التحميل) بلا لمس بيانات الصيدلية.
--   * `public.medications` تبقى كتالوج الصيدلية المحلي، ويتوقف عن لعب الدورين.
--   * النسخ الاحتياطي والتصدير يستطيعان تمييز ما هو مرجع مما هو محلي.
--
-- القاعدة الحاكمة على كل جدول صفوف مرجعية
-- (ref.source, ref.ingredient, ref.alias, ref.product, ref.product_ingredient,
--  ref.interaction):
--   source_id       NOT NULL  من أين جاء الصف
--   dataset_version NOT NULL  إلى أي إصدار ينتمي
--   review_status   NOT NULL  حالته المعرفية
--   attestation_id            من وقّع عليه، وNOT NULL عندما review_status='reviewed'
-- الجداول المستثناة ومبررها:
--   ref.attestation  هو الإقرار نفسه.
--   ref.dataset      هو سجل الإصدار، ويحمل source_snapshot بدل مصدر واحد.
--   ref.change_report سجل فرق بين إصدارين، لا صف بيانات.
-- الاختبار tests/test_ref_schema_migration.py يفرض هذا على نص الهجرة.

-- رقم الملف تغيّر من 20261212000200 إلى 20261212002300 ليكون فوق رأس المخطط.
-- كل DDL هنا متكرر آمن (IF NOT EXISTS) حتى يمر جهاز طبّق الرقم القديم من غير
-- أن يفشل على كائن موجود؛ التراجع في ملف _down يقابل ذلك بـ DROP ... IF EXISTS.
CREATE SCHEMA IF NOT EXISTS ref;

-- ============================================================================
-- 1) الإقرار: ما يجعل كلمة "مراجَع" قابلة للتحقق
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.attestation (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id       VARCHAR(120) NOT NULL,
    dataset_version  VARCHAR(80)  NOT NULL,
    -- sha256 على الصفوف الموقّع عليها بالضبط. أي صف يُضاف بعد التوقيع يغيّر
    -- الهاش، فلا يستطيع صف جديد أن يركب على توقيع قديم.
    scope_hash       CHAR(64)     NOT NULL,
    reviewer_name    VARCHAR(200) NOT NULL,
    reviewer_licence VARCHAR(80),
    reviewer_role    VARCHAR(60)  NOT NULL,
    signed_at        TIMESTAMPTZ  NOT NULL,
    signature        BYTEA        NOT NULL,
    public_key_id    VARCHAR(80)  NOT NULL,
    statement_ar     TEXT         NOT NULL,
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_ref_attestation_scope UNIQUE (dataset_id, dataset_version, scope_hash)
);

COMMENT ON TABLE ref.attestation IS
    'Human sign-off over an exact set of reference rows (scope_hash). '
    'A release may only be marked reviewed when an attestation covers it.';

-- ============================================================================
-- 2) الإصدار
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.dataset (
    dataset_id       VARCHAR(120) NOT NULL,
    version          VARCHAR(80)  NOT NULL,
    release_status   VARCHAR(30)  NOT NULL,
    review_basis     VARCHAR(30)  NOT NULL DEFAULT 'unknown',
    built_at         TIMESTAMPTZ  NOT NULL,
    -- لكل مصدر: document_id، تاريخ النشر، sha256 للنسخة التي قرأناها
    source_snapshot  JSONB        NOT NULL DEFAULT '{}'::jsonb,
    content_hash     CHAR(64)     NOT NULL,
    attestation_id   UUID         REFERENCES ref.attestation(id),
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_ref_dataset PRIMARY KEY (dataset_id, version),
    CONSTRAINT chk_ref_dataset_status CHECK (
        release_status IN ('DRAFT', 'TESTABLE', 'REVIEWED', 'DEPRECATED')
    ),
    CONSTRAINT chk_ref_dataset_review_basis CHECK (
        review_basis IN ('human_attested', 'machine_extracted', 'unknown')
    ),
    -- لا إصدار "مراجَع" بلا إقرار يغطيه
    CONSTRAINT chk_ref_dataset_reviewed_needs_attestation CHECK (
        release_status <> 'REVIEWED'
        OR (review_basis = 'human_attested' AND attestation_id IS NOT NULL)
    )
);

-- ============================================================================
-- 3) سجل المصادر: الوثيقة، نسختها، تاريخها، وحق استخدامها
--    لا يوجد جدول مصدر واحد في المخطط الحالي؛ هذا هو.
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.source (
    source_id          VARCHAR(120) PRIMARY KEY,
    title              TEXT         NOT NULL,
    publisher          VARCHAR(120) NOT NULL,
    document_id        VARCHAR(200),
    source_url         TEXT,
    published_at       DATE,
    retrieved_at       TIMESTAMPTZ  NOT NULL,
    -- نسخة الوثيقة كما قرأناها، لا كما هي اليوم على الموقع
    document_sha256    CHAR(64)     NOT NULL,
    licence            VARCHAR(80)  NOT NULL,
    licence_url        TEXT,
    licence_checked_at TIMESTAMPTZ,
    rights_basis       VARCHAR(40)  NOT NULL,
    notes_ar           TEXT,

    -- أعمدة الإثبات الأربعة
    dataset_version    VARCHAR(80)  NOT NULL,
    review_status      VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    attestation_id     UUID         REFERENCES ref.attestation(id),

    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_ref_source_rights CHECK (
        rights_basis IN (
            'official_document', 'open_licence', 'written_permission',
            'first_party_scan', 'unknown'
        )
    ),
    CONSTRAINT chk_ref_source_review_status CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    ),
    CONSTRAINT chk_ref_source_reviewed_needs_attestation CHECK (
        review_status <> 'reviewed' OR attestation_id IS NOT NULL
    )
);

COMMENT ON COLUMN ref.source.rights_basis IS
    'Right to redistribute. ''unknown'' is a real value and blocks publication: '
    'a row whose rights are unknown must not enter a published release.';

-- ============================================================================
-- 4) المادة الفعالة والمرادفات
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.ingredient (
    ingredient_id      VARCHAR(80) PRIMARY KEY,
    preferred_name     VARCHAR(255) NOT NULL,
    name_ar            VARCHAR(255),
    namespace          VARCHAR(40)  NOT NULL,
    namespace_id       VARCHAR(80),
    atc_code           VARCHAR(20),
    identity_status    VARCHAR(30)  NOT NULL DEFAULT 'observed',

    source_id          VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_version    VARCHAR(80)  NOT NULL,
    review_status      VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    attestation_id     UUID         REFERENCES ref.attestation(id),

    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_ref_ingredient_namespace CHECK (
        namespace IN ('rxcui', 'eda', 'atc', 'local')
    ),
    CONSTRAINT chk_ref_ingredient_identity CHECK (
        identity_status IN ('verified', 'observed', 'provisional')
    ),
    CONSTRAINT chk_ref_ingredient_review_status CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    ),
    CONSTRAINT chk_ref_ingredient_reviewed_needs_attestation CHECK (
        review_status <> 'reviewed' OR attestation_id IS NOT NULL
    )
);

CREATE INDEX IF NOT EXISTS idx_ref_ingredient_name ON ref.ingredient (preferred_name);

-- المرادفات: تُخرج خرائط الأسماء من الكود إلى البيانات.
-- اليوم توجد ~108 مدخلًا داخل apps/api/src/pharmaos_api/services/ddi_service.py
-- (_SCIENTIFIC_SYNONYMS, _ARABIC_INGREDIENT_SYNONYMS, _REVIEWED_INGREDIENT_KEYWORDS).
CREATE TABLE IF NOT EXISTS ref.alias (
    alias_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    alias_text      VARCHAR(255) NOT NULL,
    normalized      VARCHAR(255) NOT NULL,
    kind            VARCHAR(30)  NOT NULL,
    ingredient_id   VARCHAR(80)  NOT NULL REFERENCES ref.ingredient(ingredient_id),

    source_id       VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_version VARCHAR(80)  NOT NULL,
    review_status   VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    attestation_id  UUID         REFERENCES ref.attestation(id),

    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_ref_alias_kind CHECK (
        kind IN ('trade_name', 'scientific_name', 'arabic_common', 'misspelling')
    ),
    CONSTRAINT chk_ref_alias_review_status CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    ),
    CONSTRAINT chk_ref_alias_reviewed_needs_attestation CHECK (
        review_status <> 'reviewed' OR attestation_id IS NOT NULL
    ),
    CONSTRAINT uq_ref_alias UNIQUE (normalized, kind, ingredient_id, dataset_version)
);

CREATE INDEX IF NOT EXISTS idx_ref_alias_normalized ON ref.alias (normalized);

-- ============================================================================
-- 5) المنتج المرجعي وربطه بمكوناته
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.product (
    product_ref        VARCHAR(80) PRIMARY KEY,
    trade_name_ar      VARCHAR(255),
    trade_name_en      VARCHAR(255),
    gtin               VARCHAR(14),
    eda_registration_no VARCHAR(50),
    dosage_form        VARCHAR(60),
    strength_text      VARCHAR(80),
    pack_description   VARCHAR(120),
    manufacturer       VARCHAR(255),
    is_controlled      BOOLEAN,
    requires_prescription BOOLEAN,
    controlled_source_id VARCHAR(120) REFERENCES ref.source(source_id),

    source_id          VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_version    VARCHAR(80)  NOT NULL,
    review_status      VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    attestation_id     UUID         REFERENCES ref.attestation(id),

    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_ref_product_review_status CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    ),
    CONSTRAINT chk_ref_product_reviewed_needs_attestation CHECK (
        review_status <> 'reviewed' OR attestation_id IS NOT NULL
    ),
    CONSTRAINT chk_ref_product_gtin CHECK (gtin IS NULL OR gtin ~ '^[0-9]{14}$')
);

CREATE INDEX IF NOT EXISTS idx_ref_product_gtin ON ref.product (gtin) WHERE gtin IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ref_product_trade_ar ON ref.product (trade_name_ar);

CREATE TABLE IF NOT EXISTS ref.product_ingredient (
    product_ref     VARCHAR(80)  NOT NULL REFERENCES ref.product(product_ref),
    ingredient_id   VARCHAR(80)  NOT NULL REFERENCES ref.ingredient(ingredient_id),
    strength_value  NUMERIC(14, 6),
    strength_unit   VARCHAR(30),
    basis           VARCHAR(40)  NOT NULL,
    confidence      NUMERIC(5, 4),

    source_id       VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_version VARCHAR(80)  NOT NULL,
    review_status   VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    attestation_id  UUID         REFERENCES ref.attestation(id),

    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_ref_product_ingredient PRIMARY KEY (product_ref, ingredient_id),
    CONSTRAINT chk_ref_product_ingredient_basis CHECK (
        basis IN ('scientific_name_exact', 'smpc', 'pack_scan', 'eda_list', 'manual')
    ),
    CONSTRAINT chk_ref_product_ingredient_confidence CHECK (
        confidence IS NULL OR (confidence >= 0 AND confidence <= 1)
    ),
    CONSTRAINT chk_ref_product_ingredient_review_status CHECK (
        review_status IN ('reviewed', 'proposed', 'rejected')
    ),
    CONSTRAINT chk_ref_product_ingredient_reviewed_needs_attestation CHECK (
        review_status <> 'reviewed' OR attestation_id IS NOT NULL
    )
);

CREATE INDEX IF NOT EXISTS idx_ref_product_ingredient_ingredient
    ON ref.product_ingredient (ingredient_id, product_ref);

-- ============================================================================
-- 6) الزوج الدوائي: يعيد استخدام عقد docs/ddi-execution-plan-ar.md §3.2
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.interaction (
    pair_id             VARCHAR(120) PRIMARY KEY,
    ingredient_a        VARCHAR(80)  NOT NULL REFERENCES ref.ingredient(ingredient_id),
    ingredient_b        VARCHAR(80)  NOT NULL REFERENCES ref.ingredient(ingredient_id),
    severity_label      VARCHAR(40)  NOT NULL,
    severity_taxonomy   VARCHAR(40)  NOT NULL,
    severity_rank       SMALLINT,
    mechanism_ar        TEXT,
    effect_ar           TEXT,
    management_ar       TEXT,
    evidence_type       VARCHAR(30)  NOT NULL,
    source_section      VARCHAR(200) NOT NULL,
    source_url          TEXT,
    source_published_at DATE,
    runtime_action      VARCHAR(40)  NOT NULL,

    source_id           VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_version     VARCHAR(80)  NOT NULL,
    review_status       VARCHAR(30)  NOT NULL DEFAULT 'proposed',
    attestation_id      UUID         REFERENCES ref.attestation(id),

    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    -- ترتيب قانوني واحد لكل زوج، فلا يوجد الزوج نفسه مرتين بترتيبين
    CONSTRAINT chk_ref_interaction_pair_order CHECK (ingredient_a < ingredient_b),
    CONSTRAINT chk_ref_interaction_evidence CHECK (
        evidence_type IN ('label', 'regulatory', 'literature', 'curated', 'cross_check')
    ),
    CONSTRAINT chk_ref_interaction_runtime_action CHECK (
        runtime_action IN ('alert_and_require_ack', 'warn_only_no_block', 'suppress')
    ),
    CONSTRAINT chk_ref_interaction_review_status CHECK (
        review_status IN ('reviewed', 'proposed', 'source_evidence_unreviewed', 'rejected')
    ),
    CONSTRAINT chk_ref_interaction_reviewed_needs_attestation CHECK (
        review_status <> 'reviewed' OR attestation_id IS NOT NULL
    )
);

CREATE INDEX IF NOT EXISTS idx_ref_interaction_pair ON ref.interaction (ingredient_a, ingredient_b);

-- ============================================================================
-- 7) تقرير الفرق: ما يراه المراجع بدل 23,306 علاقة
-- ============================================================================
CREATE TABLE IF NOT EXISTS ref.change_report (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id     VARCHAR(120) NOT NULL,
    from_version   VARCHAR(80),
    to_version     VARCHAR(80)  NOT NULL,
    counts         JSONB        NOT NULL DEFAULT '{}'::jsonb,
    items          JSONB        NOT NULL DEFAULT '[]'::jsonb,
    built_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    reviewed_at    TIMESTAMPTZ,
    attestation_id UUID         REFERENCES ref.attestation(id),

    CONSTRAINT uq_ref_change_report UNIQUE (dataset_id, to_version)
);

-- نفس تنظيف M0: صف التتبع بالرقم القديم (20261212000200) يُحذف إن وُجد.
DO $$
BEGIN
    IF to_regclass('_pharmaos_migrations') IS NOT NULL THEN
        DELETE FROM _pharmaos_migrations
        WHERE version = '20261212000200_ref_schema';
    END IF;
END $$;
