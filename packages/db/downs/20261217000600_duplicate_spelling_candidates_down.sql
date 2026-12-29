-- 20261217000600_duplicate_spelling_candidates_down.sql
-- Remove the duplicate-spelling candidate: its two indexes, the fifth reason code,
-- the nullable batch, and the relaxed batch join in the review view.
--
-- The restorations refuse rather than discard. batch_id NOT NULL fails while a
-- candidate row exists with no batch, and the four-code reason check fails while one
-- holds 'possible_duplicate_spelling' - which is correct, because the old schema had
-- no way to describe either, and the questions those rows ask a pharmacist are the
-- reason the migration exists.
DROP INDEX IF EXISTS idx_catalog_quarantine_duplicate_reason;
DROP INDEX IF EXISTS uq_catalog_quarantine_duplicate_pair;

ALTER TABLE catalog_quarantine
    DROP CONSTRAINT IF EXISTS chk_catalog_quarantine_reason;
ALTER TABLE catalog_quarantine
    ADD CONSTRAINT chk_catalog_quarantine_reason CHECK (
        reason_code IN ('no_licence_holder', 'licence_holder_unregistered',
                        'source_error', 'manual')
    );

ALTER TABLE catalog_quarantine
    ALTER COLUMN batch_id SET NOT NULL;

-- The review view goes back to the inner join on the batch it had before this
-- migration (20261210001300_catalog_quarantine_review): a row with no batch was not
-- a shape that schema could hold.
CREATE OR REPLACE VIEW catalog_quarantine_review AS
SELECT
    q.id,
    q.batch_id,
    b.batch_code,
    b.source_ref,
    q.source_row,
    q.status,
    q.reason_code,
    q.reason_detail,
    q.internal_code,
    COALESCE(q.corrected_payload ->> 'trade_name_en', q.trade_name_en) AS trade_name_en,
    COALESCE(q.corrected_payload ->> 'trade_name_ar', q.trade_name_ar) AS trade_name_ar,
    COALESCE(q.corrected_payload ->> 'manufacturer', q.manufacturer) AS manufacturer,
    q.payload ->> 'scientific_name' AS scientific_name,
    q.payload ->> 'gtin' AS gtin,
    q.payload ->> 'price_egp' AS price_egp,
    (q.corrected_payload IS NOT NULL) AS was_corrected,
    q.decision,
    q.decided_at,
    q.decided_by,
    decider.username AS decided_by_username,
    decider.full_name AS decided_by_name,
    q.decision_note,
    q.medication_id,
    accepted.trade_name AS accepted_product,
    q.duplicate_of_medication_id,
    existing.id AS existing_medication_id,
    existing.trade_name AS existing_product,
    q.release_batch_id,
    q.created_at,
    q.payload,
    q.corrected_payload
FROM catalog_quarantine q
JOIN catalog_batches b ON b.id = q.batch_id
LEFT JOIN users decider ON decider.id = q.decided_by
LEFT JOIN medications accepted ON accepted.id = q.medication_id
LEFT JOIN medications existing
       ON NOT existing.is_deleted
      AND existing.name_key = medication_name_key_sql(
              COALESCE(q.corrected_payload ->> 'trade_name_en', q.trade_name_en)
          )
WHERE NOT q.is_deleted;
