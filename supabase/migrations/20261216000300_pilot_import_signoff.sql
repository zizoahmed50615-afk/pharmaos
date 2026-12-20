-- 20261216000300_pilot_import_signoff.sql
--
-- The switch-day sign-off: the artefact that settles an argument six months
-- later about whether the migration was right.
--
-- It stores the totals object the classifier produced, not a summary of it, plus
-- the pharmacy's own figures and who said the two agreed and when. A green badge
-- would not do: what makes "the switch is closed" a fact rather than a feeling
-- is the numbers as they stood at that moment and the name of the person who
-- looked at them.

ALTER TABLE catalog_import_jobs
    ADD COLUMN IF NOT EXISTS import_totals JSONB,
    ADD COLUMN IF NOT EXISTS their_figures JSONB,
    ADD COLUMN IF NOT EXISTS signed_off_by UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS signed_off_at TIMESTAMPTZ;
