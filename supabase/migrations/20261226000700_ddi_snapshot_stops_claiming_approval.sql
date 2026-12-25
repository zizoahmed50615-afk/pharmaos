-- 20261226000700 — the release record stops claiming a clinical approval that does not exist
--
-- 20261212002400 corrected the STATUS: a dataset row that claimed human approval with no
-- pharmacist signature became NOT_BUNDLED. It left the snapshot's own counters alone, so the record
-- still read "NOT_BUNDLED, clinically_approved_interactions: 307" — and a reader takes the number,
-- not the status. That is a paid product's clinical claim, and the pairs behind it were extracted by
-- a script; no pharmacist reviewed one of them.
--
-- The EXTRACTED count stays, because 307 pairs really were extracted. The APPROVED count becomes 0,
-- because none was approved. Nothing reads this key (checked across the tree before writing this:
-- no .py, .ts, .mjs or .ps1 file names it), so nothing changes behaviour and the record stops
-- saying something the product cannot support.
--
-- What the replacement dataset will need is written down and is NOT this migration's work: a source
-- per pair and a named pharmacist signature, built from scratch rather than recovered from here.

UPDATE ddi_dataset_versions
   SET source_snapshot = jsonb_set(
           source_snapshot,
           '{clinically_approved_interactions}',
           '0'::jsonb,
           true
       )
 WHERE source_snapshot ? 'clinically_approved_interactions'
   AND source_snapshot ->> 'clinically_approved_interactions' <> '0';
