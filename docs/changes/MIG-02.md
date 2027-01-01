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
  number, and the number is measured rather than asserted. The workbook is the artifact of
  `apps/api/tools/make_cutover_sample.py`, and the measurement below was taken on 2026-12-31 by
  generating it (`--out /tmp/sample2.xlsx`) and reading it with the repository's own `read_workbook`
  (`apps/api/src/pharmaos_api/services/cutover_format.py:490`), not with a parser written for the
  occasion: `sheet_rows` reports `Items: 8`, **six rows load** (rows 2, 3, 4, 7, 8, 9) and **two are
  refused** - `Items row 5 negative_quantity -2 Zincovit 30 tab` and
  `Items row 6 quantity_unreadable 12 pcs Brufen 600 30 tab`.
  Two of the generator's eight properties are not refusals, and this requirement does not count them as
  such: the pack-size disagreement becomes a `plan.pack_mismatches` entry
  (`apps/api/src/pharmaos_api/services/cutover_import.py:351`) and a warning among the item notes
  (`_item_notes`, `:428-435`), and the item with no barcode loads as a catalogue-only item - row 4
  arrives with `barcode=''` and is accepted, because no barcode rejection exists anywhere in
  `apps/api/src`. The generator's own docstring, lines 6-24, lists the eight properties it writes; it
  does not state the split, and neither did the first draft of this requirement. A class the importer
  grows later grows a row in the generator, and the test's recorded split is re-measured with it.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET as written. The generator is in the tree -
  `apps/api/tools/make_cutover_sample.py`, and it writes the workbook the numbers above come from. The
  committed fixture `apps/api/tests/__fixtures__/cutover-dry-run.xlsx` does not exist, and neither does
  `apps/api/tests/test_cutover_dry_run.py`.
  Evidence (measured 2026-12-31 on the lane branch, after the test was written): MET. The fixture
  is committed at `apps/api/tests/__fixtures__/cutover-dry-run.xlsx`, generated with `run="mig02"`,
  and `test_the_committed_workbook_is_what_the_generator_writes_today` compares its parsed rows
  against a fresh run of the generator - content, not bytes.
- FR-002 MUST account for every data row exactly once: accepted plus rejected equals rows in the sheet,
  with no row silently dropped.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. Nothing in the tree reads the workbook and
  accounts for its rows; the only reader is the importer, and no test asserts its totals against the
  sheet. The importer does report a per-sheet `accepted`/`rejected` pair
  (`apps/api/src/pharmaos_api/services/cutover_import.py:649-651`), which is the arithmetic the test has
  to check against the sheet rather than against itself.
  Evidence (measured 2026-12-31 on the lane branch): MET.
  `test_every_row_in_the_sheet_is_accounted_for_once` asserts accepted plus refused equals
  `sheet_rows["Items"]` (8), that no row is in both lists, and that the union is exactly rows 2..9.
- FR-003 MUST name, for each rejected row, its spreadsheet row number and the reason it was refused.
  Evidence (measured 2026-12-31 at `bb78e5b`): SUPPORTED in the tree, unasserted. `RejectedRow`
  (`apps/api/src/pharmaos_api/services/cutover_format.py:152-163`) carries `sheet`, `row`, `reason`,
  `detail`, `name` and the raw cells, and the CLI prints them as `<sheet> row <row>: <reason>`
  (`cutover_import.py:1342`). No test asserts that a refused row comes back with its spreadsheet row
  number, so the property rests on nobody editing the printer.
  Evidence (measured 2026-12-31 on the lane branch): MET.
  `test_the_two_refusals_name_their_row_and_their_reason` asserts the set is exactly
  `{(5, "negative_quantity"), (6, "quantity_unreadable")}`, with `-2` and `12 pcs` as the details
  and the item names as the operator would see them.
- FR-004 MUST leave every table the import can write unchanged in a dry run, proved by a before-and-after
  count per table, not by the report's own `dry_run` flag.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. The dry run exists as the importer's own flag,
  and nothing counts a table before and after it. This is the requirement that cannot be satisfied by
  reading the report: the test has to query the tables.
  Evidence (measured 2026-12-31 on the lane branch): MET.
  `test_a_dry_run_writes_nothing_to_any_table_the_import_can_write` counts eleven tables before
  and after a `dry_run=True` call and requires them equal, and
  `test_the_watched_tables_are_the_tables_a_real_import_writes` runs the real import in both of
  its shapes - a workbook whose items are new, and one whose item the catalogue already holds -
  and requires the union of what moved to be the whole list. Three tables were measured out of
  the list rather than assumed into it: `catalog_import_jobs` is written by the route that
  accepts the upload, and `medication_packaging` and `medication_price_history` did not move in
  either shape.
- FR-005 MUST produce at least one rejection for each refusal class the importer claims to handle; the
  classes are listed by name in the test, and the test fails if the list and the file's rejections
  disagree in either direction.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET, and the classes are named in the tree rather
  than invented here. For `Items` the importer refuses with `no_name`, `quantity_unreadable`, `negative_quantity`, `pack_size_invalid`, `batch_missing`, `expiry_unreadable`, `cost_unreadable`, `negative_cost`
  (`apps/api/src/pharmaos_api/services/cutover_format.py`, the `RejectedRow(SHEET_ITEMS, ...)` calls),
  and the other sheets carry their own. The test's class list is those names; it fails when the file
  produces a class the list does not carry, and when the list carries a class the file does not
  produce.
  Evidence (measured 2026-12-31 on the lane branch): PARTLY MET. The artifact produces exactly two
  classes and the test asserts that set exactly, in both directions. But the importer names eight
  for `Items`, and measured across the suite two of them have no test at all:
  `pack_size_invalid` and `batch_missing` appear in no file under `apps/api/tests/`. That is a gap
  in the suite, not in this test, and it is listed under Follow-up tasks.
- FR-006 MUST be in `apps/api/tests/suite-manifest.json` so it runs in the API gate, and MUST pass inside
  the gate's shared database as well as on a clean one.

  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. `apps/api/tests/suite-manifest.json` carries
  no entry for a cutover dry-run test, because the file it would name does not exist.
  Evidence (measured 2026-12-31 on the lane branch): MET. The file is in `files`, in a chunk of its
  own (index 76, because a new file's cost is unmeasured), and in `meta.hand_added`. Run together
  with the three neighbouring cutover files, the four collect 62 tests and 62 pass.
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
  defect in a new costume. The second draft said "5 that load and 3 that are refused", which was
  invented the same way and was also wrong in kind: it counted a pack-size disagreement and a missing
  barcode as refusals, and the tree treats the first as a flag and the second as an ordinary load. The
  requirement now carries the split a run produced - 8 rows, 6 load, 2 refused - with the command, the
  reader and the two refused rows named. Reason: a number taken from the artifact can be checked; a
  number taken from the spec's author cannot, twice over.

## Decisions

- 2026-12-31: the workbook is committed rather than generated in the test. Reason: a generated file tests
  the generator, and the operator's file is the input that matters.
- 2026-12-31: dryness is measured by row counts on every writable table, not by the report's flag. Reason:
  a flag is what the code says about itself, and the claim under test is what the database holds.
- 2026-12-31: the committed workbook is an ARTIFACT of `apps/api/tools/make_cutover_sample.py`, and the
  test asserts the committed workbook's PARSED CONTENT matches what the generator produces today.
  Reason: the tree already treats that generator as the definition of the sample, and a test that
  regenerates its own input cannot notice the generator drifting away from the file an operator would
  be given.
  Not the bytes, and this was measured rather than assumed: two consecutive runs of the generator on
  31 Dec 2026 produced `fc165cb2…` and `3330b645…`, and unzipping both shows exactly one part differs -
  `docProps/core.xml`, where openpyxl stamps `dcterms:created` and `dcterms:modified` with the wall
  clock. Every other part is identical. A byte comparison would fail every day at midnight for a reason
  that is not a row, so the test compares `read_workbook` of the committed file against `read_workbook`
  of a fresh one, sheet by sheet and field by field. A timestamp is not a row.

## Open questions

None.

## Follow-up tasks

Each of these is an FR above the tree does not meet today. The evidence line under the FR says where
that was measured.

- [x] FR-001: the fixture is committed and its parsed content is compared against a fresh run of the
      generator (not its bytes, which differ in `docProps/core.xml` on every run).
- [x] FR-002: accepted plus refused equals the sheet's own row count, and a row in neither list fails.
- [x] FR-003: a refused row comes back with its sheet, its spreadsheet row number and a reason.
- [x] FR-004: eleven tables are counted before and after a dry run and required equal; the list is
      proved from the other side by a real import in both of its shapes.
- [ ] FR-005: two of the importer's eight `Items` refusal classes - `pack_size_invalid` and
      `batch_missing` - are named in no test under `apps/api/tests/`. The artifact would have to grow a
      row for each, or the classes proved another way.
- [x] FR-006: the test is in `suite-manifest.json` (files, its own chunk, `meta.hand_added`).
