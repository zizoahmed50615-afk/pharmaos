# MIG-02 A cutover dry run reports every row, and writes nothing

Task: `MIG-02` - «اختبار cutover dry-run بملف نموذجي» (docs/ERP-MASTER-ROADMAP-v4-ar.md, Phase 2 row
MIG-02): read `Items` per the documented format, every row accepted or rejected with its row number and
reason, and no balance written in a dry run.
Date: 2026-12-31
Ref: `docs/mig-01-02` (branch, off `9422662`)

## Context

The cutover importer is how a pharmacy arrives with its opening stock, and its dry run is the only
moment an operator can see what the file will do before it does it. The roadmap asks for a test against
a representative file rather than a reading of the code, because the failure that matters is a row that
is neither accepted nor rejected - it is silently dropped - or a dry run that writes a balance while
saying it did not.

## Acceptance scenarios

### P1 A representative file is reported row by row

1. Given a workbook whose `Items` sheet follows `docs/cutover-export-format.md`, When the dry run runs,
   Then every row appears in the report as accepted or rejected, and the counts add up to the number of
   rows in the sheet. (verify: `apps/api/tests/test_cutover_dry_run.py::test_every_row_is_accounted_for`)
2. Given the same file, When the dry run runs, Then each rejected row carries its spreadsheet row number
   and a reason naming the field or rule that refused it.
   (verify: `apps/api/tests/test_cutover_dry_run.py::test_each_rejection_names_its_row_and_reason`)

### P2 A dry run writes nothing

1. Given a database with known counts, When the dry run runs, Then every table the import can write -
   items, batches, stock movements, customer and supplier balances - has the same row count afterwards.
   (verify: `apps/api/tests/test_cutover_dry_run.py::test_a_dry_run_writes_nothing_anywhere`)

### P3 The refusals are exercised, not just tolerated

1. Given a file with one row per refusal class the importer claims to handle, When the dry run runs,
   Then each class produces its own rejection, so a class that stops refusing is a red rather than a
   silently accepted row. (verify:
   `apps/api/tests/test_cutover_dry_run.py::test_each_refusal_class_refuses`)

## Functional requirements

- FR-001 MUST run the dry run against a workbook committed in the repo whose `Items` sheet follows
  `docs/cutover-export-format.md`, not against a workbook built inside the test. "Representative" is a
  number, and the number comes from the tree rather than from taste: the committed workbook carries the
  8 `Items` rows `apps/api/tools/make_cutover_sample.py` produces - 5 that load and 3 that are refused,
  one per class the generator was written to exercise (an item with no barcode, a pack size that
  disagrees with the catalogue, a quantity cell reading "12 pcs", a negative stock line). If the
  importer grows a refusal class, the generator grows a row and this number with it.
- FR-002 MUST account for every data row exactly once: accepted plus rejected equals rows in the sheet,
  with no row silently dropped.
- FR-003 MUST name, for each rejected row, its spreadsheet row number and the reason it was refused.
- FR-004 MUST leave every table the import can write unchanged in a dry run, proved by a before-and-after
  count per table, not by the report's own `dry_run` flag.
- FR-005 MUST produce at least one rejection for each refusal class the importer claims to handle; the
  classes are listed by name in the test, and the test fails if the list and the file's rejections
  disagree in either direction.
- FR-006 MUST be in `apps/api/tests/suite-manifest.json` so it runs in the API gate, and MUST pass inside
  the gate's shared database as well as on a clean one.

## Boundaries

- `apps/api/tests/test_cutover_dry_run.py` - new.
- `apps/api/tests/__fixtures__/cutover-dry-run.xlsx` - new, the representative workbook, produced by
  `apps/api/tools/make_cutover_sample.py` and committed as its artifact.
- `apps/api/tests/suite-manifest.json` - the entry that makes it run.
- No migration. No API change. No change to `cutover_import.py` unless the test finds a defect, which is
  then its own change with its own spec amendment.

## Out of scope

- A live cutover on an isolated database (MIG-03), reversibility (MIG-04) and a real pharmacy's redacted
  file (MIG-05).
- Changing the importer's rules, its file format, or its CLI.
- The Setup screen's text, which is MIG-01.

## Assumptions

- `docs/cutover-export-format.md` is the format the importer actually reads. If the two disagree, the
  document is the defect and the test records which one won.
- The importer's report already carries per-row rejections with row numbers; if it does not, FR-003 is a
  product change and this spec's boundaries grow by `cutover_import.py`.

## Amendments

- FR-001, 2026-12-31: the first draft said "40 data rows - 30 valid, 10 refused". That number was
  invented to satisfy ANALYZE's own rule against unmeasured adjectives, and inventing one is the same
  defect in a new costume. The committed workbook carries 8 `Items` rows, produced by the generator the
  tree already defines, and the requirement now names that file's own contents. Reason: a number taken
  from the artifact can be checked; a number taken from the spec's author cannot.

## Decisions

- 2026-12-31: the workbook is committed rather than generated in the test. Reason: a generated file tests
  the generator, and the operator's file is the input that matters.
- 2026-12-31: dryness is measured by row counts on every writable table, not by the report's flag. Reason:
  a flag is what the code says about itself, and the claim under test is what the database holds.
- 2026-12-31: the committed workbook is an ARTIFACT of `apps/api/tools/make_cutover_sample.py`, and the
  test asserts the committed bytes match what the generator produces today. Reason: the tree already
  treats that generator as the definition of the sample, and a test that regenerates its own input
  cannot notice the generator drifting away from the file an operator would be given.

## Open questions

None.
