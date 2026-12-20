-- 20261216000700_arabic_name_basis.sql
--
-- Where an Arabic name came from, and whether there is one at all.
--
-- The pharmacy's own inventory file carries a trade_name_ar column on all
-- 33,374 rows, which makes it a legitimate source for the items it contains -
-- and only those. But 1,667 of those rows simply repeat the Latin name there
-- ("BONITA HAIR BRUSH" against "BONITA HAIR BRUSH"), and a row that renders
-- Latin text under an Arabic heading is the same kind of lie as a forged review
-- signature: it claims a fact nobody supplied.
--
-- So the column is nullable and the basis beside it says which of three states
-- holds. No default, no inference: absent means absent.

ALTER TABLE medications
    ADD COLUMN IF NOT EXISTS arabic_name_basis VARCHAR(20);

COMMENT ON COLUMN medications.arabic_name_basis IS
    'pharmacy_file = the Arabic name came from the pharmacy''s own inventory file; absent = the file had no usable Arabic name (blank, or the Latin name repeated); not_applicable = the item did not come from a file that carries Arabic names.';

-- Backfill only what can be stated without guessing: an existing Arabic name
-- with four or more Arabic characters came from a file or a person, and the
-- distinction is not recoverable here, so it stays NULL rather than claiming a
-- provenance this migration cannot prove.
UPDATE medications
   SET arabic_name_basis = 'not_applicable'
 WHERE arabic_name_basis IS NULL
   AND trade_name_ar IS NULL
   AND import_job_id IS NULL;
