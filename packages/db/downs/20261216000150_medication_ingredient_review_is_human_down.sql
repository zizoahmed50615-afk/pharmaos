-- 20261216000100_medication_ingredient_review_is_human_down.sql
-- Remove the guard that makes 'reviewed' a human act.
--
-- The relabelling is NOT undone. The up moved machine-written rows from 'reviewed'
-- to 'pending_review', and putting them back would restore a claim that no
-- pharmacist ever made - the same two-answers-for-one-row defect the up existed to
-- end. Removing the constraint is the reversible part; restoring a false review is
-- not, so this file removes the guard and leaves the labels where the evidence put
-- them.
ALTER TABLE medication_ingredients
    DROP CONSTRAINT IF EXISTS chk_medication_ingredient_review_is_human;
