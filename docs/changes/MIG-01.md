# MIG-01 Catalog Import and Cutover Import are two paths, and the screen says so

Task: `MIG-01` - «توحيد النص داخل Setup ليصف Catalog Import ككتالوج فقط وCutover Import كافتتاحية مخزون» (docs/ERP-MASTER-ROADMAP-v4-ar.md, Phase 2 row MIG-01)
Date: 2026-12-31
Ref: `docs/mig-01-02` (branch, off `9422662`)

## Context

Two importers exist and they do different jobs. The Setup Workbook importer fills the catalogue and
writes any quantity in it to `catalog_demo_stock`, which is not stock and never reaches a sale. The
Cutover importer creates real items and real batches through `inventory_service.receive_batch`, and it
is how a pharmacy arrives with its opening balances. The roadmap's own finding is that the product
does not say this clearly enough in Setup or in the user guide, so a pharmacist can read a demo
quantity as sellable stock and a catalogue import as a migration. The defect is a sentence, and a
sentence is measurable: either the step's text names the two paths apart, or it does not.

## Acceptance scenarios

### P1 The Setup screen describes each path for what it is

1. Given a fresh install at the Setup step, When the catalogue step renders, Then its text says the
   file fills the catalogue and that any quantity in it is demo, and the words «كمية قابلة للبيع»
   appear nowhere in that step. (verify: `apps/web/src/app/(app)/setup/page.tsx` renders
   `setup.catalog.body` and `setup.catalog.columns`; a rendered-text assertion in
   `apps/web/src/lib/setup-copy.test.ts` names both strings and fails if either mentions sellable
   stock)
2. Given the same step, When the operator looks for how to bring opening stock, Then the step names
   the Cutover Import path and the command that runs it, and links the file format.
   (verify: the same rendered-text test asserts the cutover sentence and the
   `docs/cutover-export-format.md` reference are present)

### P2 The user guide keeps the two paths apart

1. Given `docs/user-guide-ar.md`, When a reader looks up imports, Then one section covers the
   catalogue path and one covers the cutover path, and neither claims the other's effect.
   (verify: `docs/user-guide-ar.md` section headings, asserted by a documentation check that the two
   headings exist and that the catalogue section does not use the word «رصيد» for demo quantities)

## Functional requirements

- FR-001 MUST describe the Setup catalogue step as filling the catalogue only.
  Evidence (measured 2026-12-31 on the lane branch, after the copy was rewritten): MET.
  `setup.catalog.body` now says the file fills the catalogue only and that any quantity in it is a demo
  figure, not stock and not dispensed, and `apps/web/src/lib/setup-copy.test.ts` asserts it against the
  dictionary and the page.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. `apps/web/src/lib/i18n.ts:4602`, key
  `setup.catalog.body`, reads «اختر ملف الأصناف (Excel). يبقى على هذا الجهاز، ويُستورد مرة واحدة فقط.»
  - where the file stays and how often it is imported, and never that it fills the catalogue only.
- FR-002 MUST NOT present a catalogue workbook's quantity as sellable or on-hand stock, in the step's
  text or in its preview.
  Evidence (measured 2026-12-31 on the lane branch): MET. `setup.catalog.preview_batches` no longer says
  batches "will be received": it says the figures are demo, are not counted as stock and are not
  dispensed, and the same test asserts both halves.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. `apps/web/src/lib/i18n.ts:4609`, key
  `setup.catalog.preview_batches`, reads «دفعات ستُستقبل: {count}، والكمية الإجمالية {qty}» - batches
  "to be received" with a total quantity, which is stock language for a number that lands in
  `catalog_demo_stock` and never reaches a sale.
- FR-003 MUST name the Cutover Import path in Setup as the way opening stock arrives, with the
  command `pharmaos-api import-cutover` and a reference to `docs/cutover-export-format.md`.
  Evidence (measured 2026-12-31 on the lane branch): MET. The step renders the cutover block - title,
  the one-sentence difference, `pharmaos-api import-cutover` in an ltr block, and the reference to
  `docs/cutover-export-format.md` - and the test asserts each key is rendered by the page, not merely
  present in the dictionary.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. Both names exist in the tree and neither is
  rendered: `docs/cutover-export-format.md` appears in the Setup page only inside a JSX comment
  (`apps/web/src/app/(app)/setup/page.tsx:664`) and `import-cutover` only as a CLI subcommand
  (`apps/api/src/pharmaos_api/cli.py:2174`). A comment that names a document is not a step that shows
  one to the pharmacist.
- FR-004 MUST give the user guide one section per path, each stating what the other does not do.
  Evidence (measured 2026-12-31 on the lane branch): MET. `docs/user-guide-ar.md` now carries section 9
  (the catalogue path) and section 10 (the cutover path), and `tools/design-rules/check-doc-sections.mjs`
  fails when either heading is missing, when either section has no body, or when the catalogue section
  uses the word for a balance. It is wired into the runner (`apps/web/package.json`,
  `apps/web/scripts/gate.mjs`, the CI design-gates list), declared in `plant-audit.json` with its two
  plants, and recorded in `gates-can-fail.json` with the floor 89 -> 90 and the ceiling unchanged.
  Evidence (measured 2026-12-31 at `bb78e5b`): NOT MET. `docs/user-guide-ar.md` carries eight numbered
  sections, their headings at lines 7, 14, 23, 30, 36, 43, 68 and 74, and none of the eight is about
  imports. `tools/design-rules/check-doc-sections.mjs` does not exist in the tree. The
  check is `node tools/design-rules/check-doc-sections.mjs user-guide-ar.md catalog-import cutover-import`,
  which fails when either heading is missing or when the catalogue section uses «رصيد» for a demo
  quantity; the script is new in this change and is named in its Boundaries.
- FR-005 MUST keep the existing preview behaviour: a preview is the same call with `dry_run=true`, so
  what the operator previews and what the import commits cannot disagree.
  (verify: `apps/web/src/lib/setup-copy.test.ts::test_the_preview_and_the_commit_are_one_call`, which
  asserts the two call sites differ only in the `dryRun` argument)
  Evidence (measured 2026-12-31 on the lane branch): MET and proved.
  `apps/web/src/lib/setup-copy.test.ts::sends the same request twice, differing only in the dry-run
  argument` reads both call sites from the page and asserts the first two arguments are equal and the
  third is `true` for the preview and `false` for the commit.
  Evidence (measured 2026-12-31 at `bb78e5b`): MET in the code, unproved by a test.
  `apps/web/src/app/(app)/setup/page.tsx:286` and `:295` both call
  `importCatalog(file, importBranch.id, true)` / `(file, importBranch.id, false)`;
  `apps/web/src/lib/api.ts:5343` takes `dryRun` as its third parameter and posts it as `dry_run` to the
  same route. `apps/web/src/lib/setup-copy.test.ts` does not exist, so nothing in the suite asserts
  the two call sites stay one call.

## Boundaries

- `apps/web/src/app/(app)/setup/page.tsx` - the catalogue step's text and its preview copy.
- `apps/web/src/lib/i18n.ts` - the `setup.catalog.*` strings.
- `apps/web/src/app/(app)/inventory/opening/page.tsx` - the opening-stock screen, if it names either
  path.
- `docs/user-guide-ar.md` - one section per path.
- `docs/cutover-export-format.md` - the format reference the Setup step points at.
- `apps/web/src/lib/setup-copy.test.ts` - new; the rendered-text test the three scenarios name.
- `tools/design-rules/check-doc-sections.mjs` - new; the documentation check FR-004 names.
- No migration. No API or wire-format change. No change to either importer's behaviour.

## Out of scope

- Running a real cutover, and any change to `cutover_import.py` or `catalog_workbook_import.py`.
- The installer's own text and the Windows rehearsal.
- MIG-03, MIG-04 and MIG-05: a live import on an isolated database, reversibility, and a real
  pharmacy's redacted file.
- Renaming either command or either module.

Six files, and the sixth is a three-line check script. The threshold is about five and the reason for
keeping six is that FR-004 has no other machine that can answer it: a user guide section is text, and a
text claim with no check is a claim that drifts.

## Assumptions

- The Arabic user guide is the guide a pharmacist reads; there is no English counterpart to keep in
  step. If one appears, FR-004 applies to it as well.
- `catalog_demo_stock` remains the only destination for a catalogue workbook's quantities. If that
  changes, FR-002 is the requirement that must be revisited first.

## Decisions

- 2026-12-31: the two paths are described, not merged. Reason: they have different effects on stock
  and different failure modes, and the roadmap's correction is that merging them in one description
  is what produced the misreading.
- 2026-12-31: the copy change carries a rendered-text test rather than a code review. Reason: the
  defect is a sentence, and a sentence nobody asserts is a sentence that drifts back.

## Open questions

None. Every choice here is a wording and placement decision under the owner's standing delegation.

## Follow-up tasks

Each of these is an FR above that the tree does not meet today; the evidence line says where it was
measured. They are the work MIG-01 still owes, and they are written as tasks rather than folded into
the FRs so that the FRs keep stating the requirement and this list keeps stating the gap.

- [ ] FR-001: rewrite `setup.catalog.body` so it says the file fills the catalogue only. The words
      that must not appear in the step are «كمية قابلة للبيع».
- [ ] FR-002: rewrite `setup.catalog.preview_batches` so the quantity in a catalogue workbook is not
      read as stock. The number is a demo figure and the sentence has to say so.
- [ ] FR-003: render the Cutover Import path, the command `pharmaos-api import-cutover` and the
      reference to `docs/cutover-export-format.md` in the Setup catalogue step, as text the operator
      reads, not as a comment the next reader of the file reads.
- [ ] FR-004: add a catalogue-import section and a cutover-import section to `docs/user-guide-ar.md`,
      and write `tools/design-rules/check-doc-sections.mjs` to refuse a guide that loses either
      heading or that uses «رصيد» for a demo quantity.
- [ ] FR-005: write `apps/web/src/lib/setup-copy.test.ts` with
      `test_the_preview_and_the_commit_are_one_call` over the two call sites, so the one-call property
      stops depending on nobody editing it.
