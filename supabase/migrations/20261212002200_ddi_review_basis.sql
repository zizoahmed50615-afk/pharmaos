-- 20261212002200_ddi_review_basis.sql
-- M0: the dataset attestation record must state HOW it was reviewed.
--
-- لماذا هذه الهجرة موجودة:
-- كان الإصدار النشط يُسجَّل بحالة CLINICALLY_APPROVED بينما لا صيدلي وقّع عليه.
-- مصدر الاعتماد سكربت آلي (tools/review_ddi_source_relations.py يعرّف
-- REVIEWER_ID = "codex_clinical_pharmacist_review_20261128")، وهجرات
-- 20261128000500 / 20261128000700 تختار pharmacist_reviewer_id بأول مستخدم
-- له دور pharmacist أو super_admin. النتيجة أن حقل "المراجع" لا يعني إنسانًا.
--
-- هذه الهجرة لا تغيّر أي تنبيه ولا أي قرار سريري. تضيف حقلًا يجعل السجل يقول
-- الحقيقة: هل راجعه إنسان، أم استُخرج آليًا، أم لا نعرف.
--
-- القيم:
--   human_attested    : مراجعة بشرية موثّقة (توقيع في M7، ويُسجَّل الآن في
--                       pharmacist_reviewer_id + reviewed_at)
--   machine_extracted : استخراج آلي من مصدر، بلا مراجعة بشرية
--   unknown           : لا ادعاء. الافتراضي لأي صف جديد، حتى يثبت العكس.
--
-- الافتراضي 'unknown' مقصود: غياب الدليل لا يصبح ادعاءً بالمراجعة.

-- الافتراضي 'unknown' مقصود: غياب الدليل لا يصبح ادعاءً بالمراجعة.
--
-- سبب IF NOT EXISTS في هذه الهجرة:
-- رقم هذا الملف تغيّر من 20261212000100 إلى 20261212002200 ليكون فوق رأس المخطط
-- (20261212002100). الجهاز الذي طبّق الرقم القديم يسجّل اسم الملف القديم في
-- _pharmaos_migrations، فيرى الملف الجديد كأنه غير مطبق ويشغّله ثانيةً. الشكل
-- المتكرر الآمن يجعل التشغيل الثاني عملية لا شيء بدل أن يفشل على عمود موجود.

ALTER TABLE ddi_dataset_versions
    ADD COLUMN IF NOT EXISTS review_basis VARCHAR(30) NOT NULL DEFAULT 'unknown';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_ddi_dataset_review_basis'
    ) THEN
        ALTER TABLE ddi_dataset_versions
            ADD CONSTRAINT chk_ddi_dataset_review_basis CHECK (
                review_basis IN ('human_attested', 'machine_extracted', 'unknown')
            );
    END IF;
END $$;

COMMENT ON COLUMN ddi_dataset_versions.review_basis IS
    'How this release was reviewed: human_attested | machine_extracted | unknown. '
    'Never derived from release_status; a CLINICALLY_APPROVED row can still be '
    'machine_extracted, and the UI must not present it as a human review.';

-- الصفوف الموجودة وقت هذه الهجرة أُنشئت كلها بخط إنتاج آلي (0.4.0 و 0.5.0)،
-- والدليل مذكور أعلاه. تصنيفها 'machine_extracted' تصحيح لسجل، لا ادعاء جديد.
-- أي صف يُنشأ بعد هذه الهجرة يبقى 'unknown' حتى يُكتب له أساسه صراحةً.
UPDATE ddi_dataset_versions
SET review_basis = 'machine_extracted'
WHERE review_basis = 'unknown';

-- جهاز طبّق هذا الملف برقمه القديم (20261212000100) يحمل في جدول التتبع صفًا
-- باسم الملف القديم. يُحذف هنا حتى لا يشير الجدول إلى ملف لم يبق له وجود.
-- to_regclass تسمح بتطبيق الملف يدويًا بـpsql خارج مشغّل الهجرات (كما في CI).
DO $$
BEGIN
    IF to_regclass('_pharmaos_migrations') IS NOT NULL THEN
        DELETE FROM _pharmaos_migrations
        WHERE version = '20261212000100_ddi_review_basis';
    END IF;
END $$;
