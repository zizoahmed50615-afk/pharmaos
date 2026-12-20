-- 20261212000300_ref_catalog_ingest.sql
-- أول شريحة تعمل: إدخال مصدر كتالوج واحد من طرف إلى طرف.
--
-- يعتمد على 20261212000200_ref_schema.sql (مخطط ref كما في مستند التصميم §5.1).
-- لا يعيد تعريف أي جدول هناك. يضيف فقط ما يحتاجه الإدخال والحراسة:
--   1. ما يشترطه سجل المصادر في خطة المصادر المجانية §4.1: عدد الصفوف ونسخة المحلّل.
--   2. قيمة حقوق صريحة لموقف «شروط EDA ساكتة» (خطة §2.2): permission_pending.
--   3. سجل تشغيل الإدخال (ref.ingest_run) الذي يحمل إنذار عدد الصفوف.
--   4. إثبات الصف داخل المصدر على ref.product، وقرار سلّم المطابقة في ref.match_decision.
--   5. بوابة نشر ترفض إصدارًا فيه مصدر حقوقه غير محسومة.
--
-- الجداول الجديدة (ingest_run, match_decision) مستثناة من قاعدة الأعمدة الأربعة
-- لأنها سجلات تشغيل وقرارات، لا صفوف بيانات مرجعية، تمامًا كـ ref.change_report.

-- ============================================================================
-- 1) ref.source: عدد الصفوف ونسخة المحلّل وآخر تشغيل
-- ============================================================================
ALTER TABLE ref.source
    ADD COLUMN row_count           INTEGER,
    ADD COLUMN parser_version      VARCHAR(40),
    ADD COLUMN last_ingest_run_id  UUID;

ALTER TABLE ref.source
    ADD CONSTRAINT chk_ref_source_row_count
        CHECK (row_count IS NULL OR row_count >= 0);

COMMENT ON COLUMN ref.source.row_count IS
    'عدد الصفوف التي أنتجها المحلّل من هذه الوثيقة في آخر تشغيل ناجح. '
    'إنذار التغيّر (±10%) يقارن رقم التشغيل الجديد بهذا الرقم.';

-- ============================================================================
-- 2) حقوق الاستخدام: قيمة رابعة صريحة
--    «unknown» تعني: لا نعرف. «permission_pending» تعني: عرفنا أن الشروط ساكتة،
--    وأن الصفوف لا تُنشر حتى تصل موافقة مكتوبة. الفرق مهم لأن الثانية حالة
--    عمل جارية بمسؤول ومتابعة، والأولى نقص في البحث.
-- ============================================================================
ALTER TABLE ref.source DROP CONSTRAINT chk_ref_source_rights;
ALTER TABLE ref.source
    ADD CONSTRAINT chk_ref_source_rights CHECK (
        rights_basis IN (
            'official_document', 'open_licence', 'written_permission',
            'first_party_scan', 'unknown', 'permission_pending'
        )
    );

-- ============================================================================
-- 3) سجل تشغيل الإدخال: الأساس الذي يجعل إنذار عدد الصفوف ممكنًا
-- ============================================================================
CREATE TABLE ref.ingest_run (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id         VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    dataset_id        VARCHAR(120) NOT NULL,
    dataset_version   VARCHAR(80)  NOT NULL,
    parser_name       VARCHAR(80)  NOT NULL,
    parser_version    VARCHAR(40)  NOT NULL,
    document_sha256   CHAR(64)     NOT NULL,
    started_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    finished_at       TIMESTAMPTZ,
    status            VARCHAR(30)  NOT NULL DEFAULT 'running',
    rows_parsed       INTEGER,
    rows_accepted     INTEGER,
    rows_rejected     INTEGER,
    prev_row_count    INTEGER,
    delta_ratio       NUMERIC(6,4),
    hold_reason_ar    TEXT,

    CONSTRAINT chk_ref_ingest_run_status CHECK (
        status IN ('running', 'succeeded', 'held', 'failed')
    ),
    CONSTRAINT chk_ref_ingest_run_counts CHECK (
        (rows_parsed IS NULL OR rows_parsed >= 0)
        AND (rows_accepted IS NULL OR rows_accepted >= 0)
        AND (rows_rejected IS NULL OR rows_rejected >= 0)
    )
);

CREATE INDEX idx_ref_ingest_run_source ON ref.ingest_run (source_id, started_at DESC);

COMMENT ON TABLE ref.ingest_run IS
    'تشغيل واحد لكل محاولة إدخال. status=held يعني أن إنذار عدد الصفوف أوقف '
    'الدفعة قبل الكتابة، والنسخة النشطة تبقى كما هي.';

-- ============================================================================
-- 4) إثبات الصف داخل المصدر، على ref.product
-- ============================================================================
ALTER TABLE ref.product
    ADD COLUMN source_row_no   INTEGER,
    ADD COLUMN source_row_hash CHAR(64),
    ADD COLUMN identity_method VARCHAR(40);

ALTER TABLE ref.product
    ADD CONSTRAINT chk_ref_product_identity_method CHECK (
        identity_method IS NULL OR identity_method IN
            ('registration', 'name_strength_form', 'none')
    );

-- صف واحد لكل (مصدر، رقم صف): إعادة تشغيل نفس الوثيقة لا تكرّر صفًا.
CREATE UNIQUE INDEX uq_ref_product_source_row
    ON ref.product (source_id, source_row_no)
    WHERE source_row_no IS NOT NULL;

-- ============================================================================
-- 5) قرار سلّم المطابقة: لماذا رُبط الصف، أو لماذا لم يُربط
-- ============================================================================
CREATE TABLE ref.match_decision (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id           VARCHAR(120) NOT NULL REFERENCES ref.source(source_id),
    source_row_no       INTEGER      NOT NULL,
    dataset_version     VARCHAR(80)  NOT NULL,
    -- الطريقة التي حكمت: رقم تسجيل، أو اسم + تركيز + شكل، أو لا شيء
    method              VARCHAR(40)  NOT NULL,
    -- النتيجة: مطابقة مؤكدة، مقترحة تحتاج مراجعة، تعارض، أو بلا مطابقة
    outcome             VARCHAR(30)  NOT NULL,
    matched_product_ref VARCHAR(80) REFERENCES ref.product(product_ref),
    identity_key        TEXT         NOT NULL,
    reason_ar           TEXT         NOT NULL,
    decided_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_ref_match_decision_method CHECK (
        method IN ('registration', 'name_strength_form', 'scientific_name', 'none')
    ),
    CONSTRAINT chk_ref_match_decision_outcome CHECK (
        outcome IN ('matched', 'proposed', 'conflict', 'unmatched', 'rejected_name_only')
    ),
    -- المطابقة المؤكدة بلا منتج مرفوضة: القرار الذي لا يشير إلى شيء ليس قرارًا.
    -- «proposed» قد تكون بلا منتج: مادتها تأتي من الاسم العلمي في ملف الصيدلية،
    -- لا من منتج مرجعي.
    CONSTRAINT chk_ref_match_decision_needs_product CHECK (
        outcome <> 'matched' OR matched_product_ref IS NOT NULL
    )
);

CREATE INDEX idx_ref_match_decision_outcome
    ON ref.match_decision (source_id, outcome);

COMMENT ON COLUMN ref.match_decision.outcome IS
    'rejected_name_only هي الحالة التي يرفضها سلّم المطابقة صراحةً: اسم تجاري '
    'وحده لا يربط مادة فعالة بمنتج. تُسجَّل كرفض مرئي، لا كصمت.';

-- ============================================================================
-- 6) بوابة النشر: إصدار فيه مصدر غير محسوم الحقوق لا يُنشر
-- ============================================================================
CREATE OR REPLACE FUNCTION ref.assert_publishable(p_dataset_id TEXT, p_version TEXT)
RETURNS VOID
LANGUAGE plpgsql
AS $$
DECLARE
    v_blocking TEXT;
BEGIN
    SELECT string_agg(DISTINCT s.source_id || ' (' || s.rights_basis || ')', ', ')
      INTO v_blocking
      FROM ref.source s
     WHERE s.dataset_version = p_version
       AND s.rights_basis IN ('unknown', 'permission_pending');

    IF v_blocking IS NOT NULL THEN
        RAISE EXCEPTION
            'النشر مرفوض: حقوق مصدر غير محسومة: %', v_blocking
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT string_agg(DISTINCT p.product_ref, ', ')
      INTO v_blocking
      FROM ref.product p
     WHERE p.dataset_version = p_version
       AND p.review_status = 'reviewed'
       AND p.attestation_id IS NULL;

    IF v_blocking IS NOT NULL THEN
        RAISE EXCEPTION
            'النشر مرفوض: صفوف مراجَعة بلا إقرار موقّع: %', v_blocking
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

COMMENT ON FUNCTION ref.assert_publishable(TEXT, TEXT) IS
    'تُنادى قبل تثبيت release_status في ref.dataset. ترفض أي إصدار يحمل مصدرًا '
    'حقوقه غير محسومة، أو صفًا مراجَعًا بلا إقرار موقّع.';
