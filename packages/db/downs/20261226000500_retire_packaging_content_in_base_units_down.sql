-- Restores medication_packaging.content_in_base_units exactly as 20261223001400 left it: numeric(12,3),
-- NOT NULL, default 1, with the comment it carried. A down that quietly improved the thing it rolls
-- back is not a down.
--
-- WHAT CANNOT BE RESTORED, and a reader of this rollback should know it: the values the column held for
-- rows created between 20261223001400 and the drop. They were 1.000 by default on every row created in
-- that window, so restoring the column gives those rows 1.000 again - which is what they had, and is
-- also the defect the drop removed. The backfill's effect on rows that existed at 20261223001400 is not
-- recoverable from anything here; it never was, because nothing recorded which rows it touched.

ALTER TABLE medication_packaging
    ADD COLUMN IF NOT EXISTS content_in_base_units NUMERIC(12, 3) NOT NULL DEFAULT 1;

COMMENT ON COLUMN medication_packaging.content_in_base_units IS
    'How many BASE units one of this level holds; quantity is always held in base units because the '
    'regulator''s caps are written in treatment duration.';
