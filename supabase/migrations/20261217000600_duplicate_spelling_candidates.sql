-- 20261217000600_duplicate_spelling_candidates.sql
-- A row the fold would have merged, but the importer did not: a person decides.
--
-- The importer now merges two spellings of one medicine only INSIDE the file it
-- is importing. That is the conservative rule - a fold is not an identity, and
-- attaching a row to a medicine the importer did not create is the one failure
-- nobody notices until the stock does not match the shelf.
--
-- The price of that rule is silence: a row whose Arabic name folds onto a
-- medicine already in the catalogue becomes a second product with nobody told.
-- So the pair is written to the review queue instead, with both products and the
-- fold, and a pharmacist decides whether they are one medicine. Nothing is
-- attached, merged or blocked; the import proceeds.
--
-- The row goes into catalog_quarantine, the queue the trust screen already reads
-- and the decision path already covers, because a queue nobody opens is not a
-- queue. Two things had to give:
--
--   * batch_id was NOT NULL, and this importer has no catalog batch - it is the
--     switch-day stock import. It becomes nullable, and the review view turns its
--     inner join on the batch into a left join so these rows are still listed.
--   * the reason vocabulary was four codes; 'possible_duplicate_spelling' is the
--     fifth.
--
-- The two product ids live in payload, not in medication_id /
-- duplicate_of_medication_id: the completeness constraint on this table says a
-- HELD row names no product, and that invariant is what makes a released row
-- evidence of a decision. A candidate is not a decision, so it must not borrow
-- the columns that record one.

ALTER TABLE catalog_quarantine
    ALTER COLUMN batch_id DROP NOT NULL;

ALTER TABLE catalog_quarantine
    DROP CONSTRAINT chk_catalog_quarantine_reason;

ALTER TABLE catalog_quarantine
    ADD CONSTRAINT chk_catalog_quarantine_reason CHECK (
        reason_code IN ('no_licence_holder', 'licence_holder_unregistered',
                        'source_error', 'manual', 'possible_duplicate_spelling')
    );

-- One candidate per pair. Importing the same file again must not queue the same
-- question twice: the pair is the identity of the candidate, not the run.
CREATE UNIQUE INDEX IF NOT EXISTS uq_catalog_quarantine_duplicate_pair
    ON catalog_quarantine (
        (payload ->> 'medication_id'),
        (payload ->> 'existing_medication_id')
    )
    WHERE reason_code = 'possible_duplicate_spelling' AND NOT is_deleted;

CREATE INDEX IF NOT EXISTS idx_catalog_quarantine_duplicate_reason
    ON catalog_quarantine (reason_code, source_row)
    WHERE reason_code = 'possible_duplicate_spelling' AND NOT is_deleted;

COMMENT ON COLUMN catalog_quarantine.payload IS
    'The row as the source wrote it. For reason possible_duplicate_spelling it also carries '
    'fold, medication_id (the product this import created) and existing_medication_id (the '
    'product the fold matched), so a reviewer sees both sides of the pair.';

-- The review list, with the batch join relaxed: a candidate row has no batch.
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
LEFT JOIN catalog_batches b ON b.id = q.batch_id
LEFT JOIN users decider ON decider.id = q.decided_by
LEFT JOIN medications accepted ON accepted.id = q.medication_id
LEFT JOIN medications existing
       ON NOT existing.is_deleted
      AND existing.name_key = medication_name_key_sql(
              COALESCE(q.corrected_payload ->> 'trade_name_en', q.trade_name_en)
          )
WHERE NOT q.is_deleted;

COMMENT ON VIEW catalog_quarantine_review IS
    'The quarantine review list: why a row was held, what it says, who decided what, '
    'and the existing product an acceptance would join (existing_product). A row may '
    'belong to no catalog batch (the switch-day import), so the batch join is optional.';
