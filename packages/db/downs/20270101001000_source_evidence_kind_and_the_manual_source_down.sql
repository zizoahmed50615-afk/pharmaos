-- Manual inverse. Roll the application back before running this file.
--
-- The seeded manual-verification row is removed only when no decision refers to
-- it: once a pharmacist has recorded a decision against that source, deleting the
-- row would delete the provenance of a real decision, so the inverse leaves both
-- the row and the column in place instead and says so by failing the NOT NULL
-- restore below. An additive column is the safe direction for an app-only
-- rollback; a fabricated sha256 is not.
ALTER TABLE ref.source DROP CONSTRAINT IF EXISTS source_evidence_matches_its_kind;
ALTER TABLE ref.source DROP CONSTRAINT IF EXISTS source_evidence_kind_is_known;

DELETE FROM ref.source s
 WHERE s.source_id = 'eda_eddb_manual_verification'
   AND NOT EXISTS (
       SELECT 1 FROM ref.product_ingredient p WHERE p.source_id = s.source_id
   );

ALTER TABLE ref.source DROP COLUMN IF EXISTS evidence_kind;

-- Restores the constraint the migration relaxed. Fails, deliberately, if a
-- human-verification row still exists and would have to be given a fake hash.
ALTER TABLE ref.source ALTER COLUMN retrieved_at SET NOT NULL;
ALTER TABLE ref.source ALTER COLUMN document_sha256 SET NOT NULL;
