# LANDING.md - the audit details block, and the three checks that were scoped past it

Base: `feat/enterprise-transformation` at `042f222` (2026-12-22); `git apply --check` is also clean
on `729cbec`, the tip the branch moved to while this was written (that commit touches
`check-rescued-guards.mjs` and nothing in the harness). Nothing here is committed or pushed;
`integration` and `main` are untouched. No product source changes: the panel's fix landed earlier,
and this patch is about the checks that were supposed to catch it.

## What was already on the branch, and what was not

Three widenings were already in the tree when I started, and the brief's first two asks were
therefore already satisfied on paper:

- `states/audit.mjs` A1pop computed `rawKeys` over `[data-audit-grid]` (the sheet), not
  `[data-audit-row] td` (the rows).
- `check-raw-keys.mjs` carried `audit` in `PAGES` and a written rule for how a page gets on the
  list, plus a printed denominator for registry pages the list does not sweep.
- A8details read the block's `<dl>` and asserted no raw identifier in a label, every money value
  with its unit, the row above printing the same amount, and the facts the block exists for.

What none of them had was a plant. Planting is what found the residue, and it is the reason this
patch exists rather than a report that says "already done":

1. **A1pop can never see the block.** Its frame is the everyday one; the disclosure is closed, so
   the details row is not in the document. The widened population is real, but on the frame that
   computes it the block is absent - so the widening could not have caught the defect it was
   written for.
2. **A8details read the `<dl>`, not the block.** The sentence above the list and the whole recorded
   reason below it are siblings in the same `colSpan` cell. A stored key printed in the sentence
   passed the assertion: I planted `discount_amount` there and A8details returned `ok: true`.

Both are the same failure the brief names - a check that went green after a widening has proved
nothing - so the patch closes them and then proves every one of the three bites.

The sentence that belongs with the second finding, and now sits in `states/audit.mjs` beside the
assertion, is not "the check was scoped wrong". It is: **the check and the defect were in different
elements of one cell.** The block is one `td`; the assertion read the element inside it that looked
like the block (the definition list) and the defect lived in its siblings - the sentence above it
and the whole reason below it. So the next person widening this reads the CELL, the element a reader
sees as the block, not the element the previous assertion happened to start from. The same shape is
waiting in every panel built as a `<dl>` beside a sentence.

## What changed

`apps/web/harness/states/_shared.mjs`
: One exported `rawIdentifierSweep(root)`: every text node under `root`, skipping literal islands
  (`code`, `[data-i18n-code]`) the way `check-raw-keys.mjs` does, matched against the two shapes
  that mean "a stored name reached a person" - a snake_case fragment (`discount_amount`,
  `opening_approve`) and the `audit.` namespace. It returns the hits **and the number of text nodes
  it read**, because a sweep that prints only its findings cannot be checked for having looked.

`apps/web/harness/states/audit.mjs`
: A1pop and A8details both sweep with that one function instead of two regexes that drift. A1pop
  keeps the sheet population and its printed denominator (`sheetTextNodes: 142`). A8details now
  sweeps **the block cell** (sentence, whole reason and `<dl>`), and also **the sheet on the frame
  where the block is open** - which is the only frame where the expansion exists, so it is the only
  frame on which the sheet population can reach it. `rawSheet` is asserted zero beside `raw`.

`apps/web/harness/check-raw-keys.mjs`
: No behaviour change. One paragraph stating what a swept page still does not cover: the sweep
  renders each page in its **default** state, so a fact behind a disclosure is not in the document;
  the audit block is measured by the state that opens it, not here. A page on the list is a page
  whose default view has been swept, which is narrower than "this page is clean".

`tools/design-rules/plant-audit.json`
: The `check:rawkeys` row said `plant: "--self-test"`. That file has no `--self-test` mode, so the
  row described a run nobody could perform - a string counted as a plant, which is the failure
  `check-gate-manifest.mjs` warns about in its own header. The row now records the plant that
  exists, with its output.

## What each check now covers, and what it still cannot

**1. `states/audit.mjs` - A1pop, the sheet population**

- Covers: every text node in the sheet, including the header row and anything a future composition
  puts in the table outside a `[data-audit-row]` cell. Literal islands are skipped by element, not
  by a list of values.
- Cannot: the details block (the disclosure is closed on this frame - A8details carries that
  question), a dotted key from another namespace (`finance.method_bank` is `check-raw-keys`'s
  question, not this sheet's), and attributes such as `title` or `aria-label`, which are not text
  nodes.

**2. `check-raw-keys.mjs` - the page sweep**

- Covers: the default state of each page on `PAGES`, both widths, with the registry cross-check
  printing the pages the list does not reach (today: 37 harness pages, 17 swept, 20 named).
- Cannot: any fact behind a disclosure, because the sweep renders the page's default state; the 20
  registry pages still off the list; and a token inside a literal island, by design.

**3. `states/audit.mjs` - A8details, the block**

- Covers: no raw identifier anywhere in the block text (sentence, whole reason, `<dl>`), no raw key
  in a label position, every `[data-audit-meta-value]` carrying its unit, the row above printing the
  same amount, the total's label not being the bare word, the quotation intact, and no stored
  currency code where the product has a symbol.
- Cannot: a key printed only in a *second* row's expansion (this frame opens the first row's), and
  a unitless amount rendered outside `[data-audit-meta-value]` (the row's own amounts are covered by
  A1pop's `moneyWithUnitAll`).

## The proofs

Every plant is applied to `apps/web/src/app/(app)/audit/page.tsx`, the owning state is run against
it through the real render harness, and the plant is removed before the next one:

```
HARNESS_PAGE=audit HARNESS_ALLOW_BARE_FRAMES=1 HARNESS_STATE=<state> node harness/render.mjs
```

A green run writes 10 frames (5 widths x 2 themes); a failed assertion refuses and writes none, so
`arms=0` is the harness saying nothing was photographed.

Clean tree:

```
clean-A1pop      exit=0 arms=10  state A1pop      {"ok":true,"rows":12,"rawKeys":[],"sheetTextNodes":142,...}
clean-A8details  exit=0 arms=10  state A8details  {"ok":true,"detailsOpen":true,"raw":[],"rawSheet":[],"rawLabels":[],"moneyWithUnit":3,...}
```

Plants, each one red and naming the thing it planted:

| plant | what was printed on the screen | check | result |
| --- | --- | --- | --- |
| `{'entity_reference'}` in a `<th>` label | a stored key in the sheet, outside every row cell | A1pop | exit=1 arms=0 `rawKeys:["entity_reference"]` |
| same | same | A8details | exit=1 arms=0 `rawSheet:["entity_reference"]` |
| `' · discount_amount'` in the block's sentence | a stored key in the block, outside the `<dl>` | A8details | exit=1 arms=0 `raw:["discount_amount"]` |
| `{'source_ip'}` in a `<dt>` label | a stored key in the label position | A8details | exit=1 arms=0 `raw:["source_ip"] rawLabels:["source_ip"]` |
| `{String(value)}` for money in `MetaPair` | an amount with no unit | A8details | exit=1 arms=0 `money:["37.50","ج.م","337.50"] moneyWithUnit:1` |

The second row is the one that matters for the first check: the sheet population fires on the frame
that has the block open. The third row is the residue this patch closes - that same plant returned
`ok: true` before it.

`check-raw-keys.mjs`, on the page the row was missing:

```
$ node harness/check-raw-keys.mjs --widths 1440 --pages audit
audit at 1440px: 187 text nodes, 0 key-shaped tokens          exit 0
$ node harness/check-raw-keys.mjs --widths 1440 --plant --plant-page audit
audit at 1440px: plant injected, 1 key-shaped tokens visible
PLANT CAUGHT: a raw i18n key rendered on screen is reported, so the check can fail    exit 1
```

The whole gate, with `audit` on the list at both widths:

```
34 page-width rows, 3736 text nodes scanned, 0 not measured, 0 excluded, 0 key-shaped tokens   exit 0
registry: 37 harness pages, 17 swept here, 20 not on the list
```

## Did the widening fire on anything it was never meant to judge?

No, and the run says so with a denominator rather than a verdict: the sheet sweep reads 142 text
nodes on A1pop and returns nothing, and the block sweep reads the block and returns nothing, on all
ten arms of both states. If it had, the finding would be named here and the population narrowed to
the block rather than suppressed - the brief's constraint. The rule is also narrow by construction:
two shapes that only a stored name produces, and literal islands skipped by element.

## Gates run on the patched tree

- `check:rawkeys` - green, 34 rows / 3736 nodes (above).
- `check:harness-parses` - 188 modules parse.
- `check:states-import` - 23 state modules import in Node, 0 failed.
- `check:states-queue` - 236 states, 22 files, no collision.
- `check:state-pages`, `check:state-params` - green.
- `check:manifest` - 107 gates, 107 with a plant, 0 UNPROVEN.

Two gates are red on this branch and were red before this patch, unchanged by it (verified by
stashing the patch and re-running both):

- `check:state-copy-literals` - `harness/states/misc.mjs` pins «إجمالي المبيعات» of
  `analytics.gross_sales`.
- `check:manifest` - `tools/design-rules/check-enum-in-dom.mjs` is invoked by nothing.

## In two sentences, for the record

What this patch guarantees that the tree did not: a stored identifier, a unitless amount or a raw key in the
audit details block now fails a frame that opens the block (A8details sweeps the whole colSpan cell and the
sheet with it open), and the sheet sweep in A1pop reaches every text node in the table rather than the rows'
cells - each proved by planting the defect and watching the check go red naming it.

What it still cannot see: the block on the closed frame (A1pop is the everyday frame, so the expansion is not
in its document), attributes rather than text nodes (a key in `title` or `aria-label` is not read), and the
disclosure itself in `check-raw-keys.mjs`, which renders default states only and still leaves 20 of the 37
registry pages off its list.

## Re-running the proof

```
cd apps/web
HARNESS_BUILD_ONLY=1 HARNESS_ALLOW_BARE_FRAMES=1 node harness/render.mjs   # build the bundle
HARNESS_PAGE=audit HARNESS_STATE=A1pop HARNESS_ALLOW_BARE_FRAMES=1 node harness/render.mjs
HARNESS_PAGE=audit HARNESS_STATE=A8details HARNESS_ALLOW_BARE_FRAMES=1 node harness/render.mjs
node harness/check-raw-keys.mjs --widths 1440 --plant --plant-page audit   # exit 1
```

To plant again, put one of the five edits in `src/app/(app)/audit/page.tsx`, run the state above,
and expect the verdict printed in the table.
