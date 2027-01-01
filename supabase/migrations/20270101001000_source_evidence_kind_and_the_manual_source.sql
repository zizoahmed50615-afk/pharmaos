-- 20270101001000 — a source's row says what KIND of evidence it rests on, and the
-- manual verification source finally exists in the database.
--
-- THE DEFECT. ref.source is reference data. `sources.py:55` declares the manual
-- verification source (eda_eddb_manual_verification) in the registry, and nothing
-- created its row: no migration, no seed. `queue.decide()` writes
-- ref.product_ingredient with that source_id, and that column is a foreign key to
-- ref.source(source_id). So on a freshly migrated install the first manual
-- verification decision failed with
--   insert or update on table "product_ingredient" violates foreign key constraint
--   "product_ingredient_source_id_fkey"
--   DETAIL: Key (source_id)=(eda_eddb_manual_verification) is not present in table "source".
-- A pharmacy could not record a single decision taken by a pharmacist. The row
-- belongs in reference data, so it is created here and not in a test fixture.
--
-- WHY A KIND COLUMN RATHER THAN A PLACEHOLDER. retrieved_at and document_sha256
-- were NOT NULL because every source was a downloaded document. A human
-- verification has no file to hash and no download time. Filling either with a
-- zero hash or an invented timestamp would put a value in a provenance table that
-- satisfies its constraint while meaning nothing, which is worse than the missing
-- row: a reader would trust it. So both relax to nullable, and a new column says
-- which kind of evidence the row is, with a constraint that can fail:
--
--   evidence_kind = 'document'          -> retrieved_at AND document_sha256 present
--   evidence_kind = 'human_verification' -> neither present
--
-- The time and the actor of an individual decision already live on the decision
-- record (catalog_review_decision.decided_at / decided_by); they are not
-- duplicated onto the source row.
--
-- SAFE ON EXISTING DATA. Both columns were NOT NULL until this migration, so every
-- existing row already carries a sha256 and a retrieval time; the backfill marks
-- them 'document' and the new constraint holds without a single fabricated value.

ALTER TABLE ref.source ADD COLUMN IF NOT EXISTS evidence_kind VARCHAR(20);

UPDATE ref.source
   SET evidence_kind = CASE
         WHEN document_sha256 IS NOT NULL THEN 'document'
         ELSE 'human_verification'
       END
 WHERE evidence_kind IS NULL;

ALTER TABLE ref.source ALTER COLUMN evidence_kind SET DEFAULT 'document';
ALTER TABLE ref.source ALTER COLUMN evidence_kind SET NOT NULL;

ALTER TABLE ref.source DROP CONSTRAINT IF EXISTS source_evidence_kind_is_known;
ALTER TABLE ref.source ADD CONSTRAINT source_evidence_kind_is_known
    CHECK (evidence_kind IN ('document', 'human_verification'));

ALTER TABLE ref.source ALTER COLUMN retrieved_at DROP NOT NULL;
ALTER TABLE ref.source ALTER COLUMN document_sha256 DROP NOT NULL;

ALTER TABLE ref.source DROP CONSTRAINT IF EXISTS source_evidence_matches_its_kind;
ALTER TABLE ref.source ADD CONSTRAINT source_evidence_matches_its_kind CHECK (
    (evidence_kind = 'document'
        AND retrieved_at IS NOT NULL
        AND document_sha256 IS NOT NULL)
    OR
    (evidence_kind = 'human_verification'
        AND retrieved_at IS NULL
        AND document_sha256 IS NULL)
);

-- The row itself. Idempotent: a database that already carries it (an install that
-- ran a load of this source) keeps its own row untouched.
INSERT INTO ref.source (
    source_id, title, publisher, document_id, source_url, published_at,
    retrieved_at, document_sha256, licence, licence_url, licence_checked_at,
    rights_basis, notes_ar, dataset_version, review_status, row_count,
    parser_version, evidence_kind
) VALUES (
    'eda_eddb_manual_verification',
    'تحقق فردي بشري من صفحات EDDB الرسمية',
    'EDA',
    NULL,
    'https://www.edaegypt.gov.eg/',
    NULL,
    NULL,
    NULL,
    'unknown',
    NULL,
    NULL,
    'permission_pending',
    'ليست وثيقة تُنسخ، بل مصدر قرار بشري: صيدلي يفتح صفحة المنتج في EDDB ويسجّل ما رآه (رقم التسجيل، المادة الفعالة، التاريخ). كل قرار يحمل من اتخذه وعلى أي أساس. الحقوق كما هي في قائمة EDA: permission_pending.',
    'manual_verification',
    'proposed',
    NULL,
    'manual-1.0.0',
    'human_verification'
)
ON CONFLICT (source_id) DO NOTHING;
