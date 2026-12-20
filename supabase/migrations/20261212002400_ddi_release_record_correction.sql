-- 20261212002400_ddi_release_record_correction.sql
-- تصحيح سجل، لا قرار على البيانات.
--
-- الصف الذي أدخلته الهجرة 20261128000700 يقول عن الإصدار 0.5.0-approved:
--   release_status = 'CLINICALLY_APPROVED'، source_snapshot.approved_interactions = 307
--   pharmacist_reviewer_id = أول مستخدم له دور pharmacist أو super_admin
-- بينما الحزمة التي تُثبَّت على الجهاز لا تحمل مجموعة تداخلات إطلاقًا
-- (NOT_BUNDLED)، ولا صيدلي راجع الأزواج (من أنتجها سكربت، انظر
-- tools/review_ddi_source_relations.py:25). أي قارئ لهذا الصف، اليوم أو بعد سنة،
-- يقرأ ادعاءين غير صحيحين: أن الجهاز يملك 307 أزواج معتمدة، وأن إنسانًا وقّع عليها.
--
-- هذه الهجرة تجعل الصف يقول ما هو صحيح:
--   1. NOT_BUNDLED قيمة مسموحة في release_status.
--   2. الصفوف التي تدّعي اعتمادًا بشريًا تصبح NOT_BUNDLED و machine_extracted.
--   3. هوية المراجع الآلي تُفرَّغ: لا أحد راجع، فلا يُنسب لأحد.
--
-- لا يقرأ أي مسار في التطبيق هذا الجدول وقت التشغيل (المحرّك يقرأ manifest.json
-- من الحزمة المثبتة)، فالتغيير تصحيح سجل بلا أثر على أي تنبيه أو فحص.

-- ─────────────────────────────────────────────────────────────────────────────
-- 1) توسيع قيد release_status ليقبل NOT_BUNDLED
--    القيد الحالي أُنشئ بلا اسم داخل الهجرة 20261128000200، فاسمه التلقائي
--    ddi_dataset_versions_release_status_check. نبحث عنه بالوصف لا بالاسم،
--    حتى يعمل الملف إن أُعيد تسميته لاحقًا، ثم نضيف قيدًا مسمّى صريحًا.
-- ─────────────────────────────────────────────────────────────────────────────
DO $$
DECLARE
    v_constraint TEXT;
BEGIN
    FOR v_constraint IN
        SELECT c.conname
        FROM pg_constraint c
        WHERE c.conrelid = 'ddi_dataset_versions'::regclass
          AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) ILIKE '%release_status%'
    LOOP
        EXECUTE format(
            'ALTER TABLE ddi_dataset_versions DROP CONSTRAINT %I', v_constraint
        );
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_ddi_dataset_release_status'
    ) THEN
        ALTER TABLE ddi_dataset_versions
            ADD CONSTRAINT chk_ddi_dataset_release_status CHECK (
                release_status IN (
                    'TESTABLE_NOT_RELEASE_READY',
                    'CLINICALLY_APPROVED',
                    'DEPRECATED',
                    -- الحزمة المثبتة على الجهاز لا تحمل مجموعة بيانات تداخلات.
                    -- هذه القيمة تصف حالة النشر، وليست حكمًا على جودة البيانات.
                    'NOT_BUNDLED'
                )
            );
    END IF;
END $$;

COMMENT ON COLUMN ddi_dataset_versions.release_status IS
    'Deployment state of a release: TESTABLE_NOT_RELEASE_READY | CLINICALLY_APPROVED '
    '| DEPRECATED | NOT_BUNDLED. NOT_BUNDLED means the installer ships no dataset, '
    'whatever the dataset itself contains.';

-- ─────────────────────────────────────────────────────────────────────────────
-- 2) تصحيح الصفوف التي تدّعي اعتمادًا بشريًا وهي ليست كذلك
--    النطاق صريح: الإصداران اللذان أنتجتهما خطوة الاستخراج الآلية. أي إصدار
--    جديد يُسجَّل بحالته الصحيحة من البداية ولا يمسّه هذا الملف.
-- ─────────────────────────────────────────────────────────────────────────────
UPDATE ddi_dataset_versions
SET release_status       = 'NOT_BUNDLED',
    review_basis         = 'machine_extracted',
    is_active            = FALSE,
    pharmacist_reviewer_id = NULL,
    reviewed_at          = NULL,
    activated_at         = NULL,
    updated_at           = NOW()
WHERE dataset_version IN ('0.4.0-approved', '0.5.0-approved')
  AND dataset_id = 'pharmaos-free-source-ddi-organized';

COMMENT ON COLUMN ddi_dataset_versions.pharmacist_reviewer_id IS
    'Set only by a human attestation covering this release. NULL means no human '
    'reviewed it. A machine-extracted release must leave this NULL even when '
    'review_basis is machine_extracted and release_status is CLINICALLY_APPROVED.';
