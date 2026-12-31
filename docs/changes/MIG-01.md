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
- FR-002 MUST NOT present a catalogue workbook's quantity as sellable or on-hand stock, in the step's
  text or in its preview.
- FR-003 MUST name the Cutover Import path in Setup as the way opening stock arrives, with the
  command `pharmaos-api import-cutover` and a reference to `docs/cutover-export-format.md`.
- FR-004 MUST give the user guide one section per path, each stating what the other does not do. The
  check is `node tools/design-rules/check-doc-sections.mjs user-guide-ar.md catalog-import cutover-import`,
  which fails when either heading is missing or when the catalogue section uses «رصيد» for a demo
  quantity; the script is new in this change and is named in its Boundaries.
- FR-005 MUST keep the existing preview behaviour: a preview is the same call with `dry_run=true`, so
  what the operator previews and what the import commits cannot disagree.
  (verify: `apps/web/src/lib/setup-copy.test.ts::test_the_preview_and_the_commit_are_one_call`, which
  asserts the two call sites differ only in the `dryRun` argument)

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
