-- 20261216000100_medication_ingredient_review_is_human.sql
--
-- 'reviewed' on a medication_ingredients row means a pharmacist looked at this
-- link and decided it was right. It is a safety state: the interaction check and
-- the medication editor both read it as one, and ddi_service.mapping_review_verified
-- treats only a human-attested source as a verified review.
--
-- Nothing enforced that. Three writers had produced 'reviewed' rows: the
-- pharmacist editor (manual_pharmacist_review), the catalog save hook and the
-- catalogue import (catalog_exact_ingredient_sync), and two SQL migrations
-- (ddi_dataset_v0.4.0_manual_review, ddi_dataset_v0.4.0_scientific_match) - the
-- last of which compared a regex against scientific_name. The code already knew:
-- _MAPPING_SOURCE_REVIEW_BASIS classifies every one of those machine sources as
-- MACHINE_EXTRACTED, while the column said 'reviewed'. Two answers for one row.
--
-- From here the word belongs to the human act. A machine match lands as
-- 'pending_review' and says so, and the constraint below refuses anything else.

-- 1. Rows a machine wrote are relabelled to what they are. Nothing is deleted:
--    the identity evidence stays, only the claim of review goes.
UPDATE medication_ingredients
SET mapping_status = 'pending_review',
    updated_at = NOW()
WHERE mapping_status = 'reviewed'
  AND mapping_source <> 'manual_pharmacist_review';

-- 2. And it cannot happen again. The single human source is named literally: a
--    new write path has to change this constraint to claim a review, which is a
--    reviewable act in a diff rather than a line nobody reads.
-- Guarded rather than bare: a database where this constraint was already added
-- by hand (an operator fixing a device, a partially applied run) must converge to
-- the same state as one that never saw it, not fail the upgrade.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_medication_ingredient_review_is_human'
    ) THEN
        ALTER TABLE medication_ingredients
            ADD CONSTRAINT chk_medication_ingredient_review_is_human CHECK (
                mapping_status <> 'reviewed' OR mapping_source = 'manual_pharmacist_review'
            );
    END IF;
END $$;
