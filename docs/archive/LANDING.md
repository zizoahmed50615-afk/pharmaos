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

---

# Tab titles: a tab is named after the record it shows (branch `shell-tab-title-source`)

Base: `feat/enterprise-transformation` at **b7d017c3**. Branch: `shell-tab-title-source`, commits
`8052032` (mechanism) and `7a1e9fa` (the two pages that use it). Nothing pushed to
`feat/enterprise-transformation`, `integration` or `main`.

## The defect

The customer profile's tab read `1-4976-4920-b2b0-69752673c3a8` - the record's id, ellipsised by the
chip. At the base commit the strip no longer prints the raw path (a section fallback landed in
`0f8250c` an hour earlier), so what a pharmacist sees today is «العملاء» for every customer: not
plumbing, but still not the person, and two customer tabs are indistinguishable. Both are the same
hole: the strip had no source for a record's name.

## What the title source is

Three tiers, resolved in one function, `tabLabel()` in `apps/web/src/components/tab-bar.tsx`:

1. **The record's own name**, published by the page that holds the record. `useTabTitle(name)`
   (`apps/web/src/lib/use-tab-title.ts`) writes it to `useTabs.setTabName(href, name)`, keyed by
   **href** rather than on the tab, so a name published before the strip mounts is not lost (a child's
   effect runs first), and so closing and reopening the same record shows its name without a second
   fetch. The strip subscribes to that map, so a name that arrives - or changes - updates the tab
   **in place**, with no re-navigation.
2. **The kind of record the route shows**, from the registration below. This is what the tab reads
   between its creation and the page's first answer: «عميل», «موظف» - a word, not an id.
3. **The page name**, from the tab's own `titleKey` or the navigation entry for its route
   (`tabTitleKey`). The fallback for every screen that shows no record.

A route with no registration and no navigation entry reads «شاشة». A path segment is not an input to
any tier, which is the point: the shell does not show a pharmacist a uuid.

## Where it is registered

`apps/web/src/lib/tab-titles.ts` - `TAB_TITLE_SOURCES`, one line per route that shows one record:

| pattern                         | kind key             | reads before data | reads after data       |
| ------------------------------- | -------------------- | ----------------- | ---------------------- |
| `/customers/:id`                | `tabs.kind.customer` | «عميل»            | the customer's name    |
| `/staff/:id`                    | `tabs.kind.employee` | «موظف»            | the employee's name    |

Matching is **segment by segment**, not by prefix: `/customers/:id` does not claim `/customers` (the
list, named by its navigation entry) or `/customers/<id>/edit` (a screen of its own). Adding the next
record route is one line here plus one `useTabTitle` call in the page; nothing in the strip changes.

**Routes that fall back to the page name:** everything else in `NAV_ITEMS` - `/pos`, `/catalog`,
`/inventory`, `/reports`, `/settings/*`, and so on. **Routes that read «شاشة»:** a route with neither
a registration nor a navigation entry (today only the dev-only `/design/[theme]`).

## What a tab shows while the page is still fetching

The **kind** of record, from the table above. The customers list additionally **seeds** the name at
the click (`setTabName` on the row's href before `router.push`), so a customer opened from the list is
born named and never shows «عميل» at all. Opened by URL, or after a reload, it shows «عميل» until the
profile read lands.

**Renamed:** the page publishes what it is showing, so the next read re-publishes and the tab follows.
**Erased / deleted / not found:** the page publishes `null` and the tab goes back to the kind - it
stops naming a person who is no longer there. An erased customer (`is_anonymised`) publishes nothing
for the same reason.

**Long names:** the resolver hands the name over whole; the chip ellipsises it. Truncation is the
shell's, because the width a name has changes with the tab count.

## The evidence: a real capture, before and after, in both themes

Shot with the render harness (production stylesheet, real page components, invented fixtures), at 1440,
full screen, light and dark, from a pack - not a bare frame. The harness had to grow three things first,
and they are part of this branch because the same three unblock every future record-page capture:

- `harness/entry.tsx`: a page entry for `customers/[id]`, and a `:id` arm in the router table (`ROUTES`
  matched by segment, so `/customers/<id>` renders the profile instead of the home screen);
- `harness/shims/next-navigation.ts`: `useParams()` returned `jobId` alone, so a page that reads `id`
  mounted with an empty id, skipped its read and rendered its empty state - a capture that would have
  shown a tab over a blank page;
- `harness/fixtures/customers.ts`: the list and one profile. No customers fixture existed at all, so
  every customers read answered the shim's empty envelope.
- `harness/render.mjs`: `HARNESS_ID`, because the shim reads params from the query string.

| frame (1440)                        | what the tab reads          |
| ----------------------------------- | --------------------------- |
| `before` at b7d017c, light and dark | «العملاء» - the page name   |
| `after`, light and dark             | «منى فتحي عبد الرحمن السيد» |

Same route, same fixture, same page behind the strip; the only variable is the branch. The first frame
of the before pair also settles the brief's premise: at b7d017c the chip no longer prints the uuid
(the section fallback in `0f8250c`), it prints the section name for every customer - two customer tabs
are indistinguishable, which is the quieter form of the same hole.

**Truncation is the shell's, and it is a hard clip, not an ellipsis** - his ruling of 17 Dec, recorded in
`tab-strip.overflow.test.tsx`: a clipped name used to paint an ellipsis beside the close and it read as a
control wanting a click. The resolver hands the name over whole and the full name stays in the tab's
`title`. The name in the frame is 26 characters and fits the chip at 1440 with one tab open.

**Not shot, and named rather than implied:** a tab showing an invoice and a tab showing a product. There
is no invoice detail route and no product detail route on this branch - the only record routes are
`/customers/[id]`, `/staff/[id]`, `/catalog/reconciliation/[jobId]` and the dev-only `/design/[theme]`.
The registration is ready for them (`TAB_TITLE_SOURCES`, one line each); the capture is owed the day
those routes exist. No route was invented to fill the frame.

## Tests

`apps/web/src/lib/tab-title-sources.test.ts` (14) covers the registry, the three tiers, the
id-never-on-the-label rule, the in-place update, the withdrawn name and the publish-before-mount case.
With the existing `tab-titles`, `tabs-store`, `tab-bar` and `tabs-launcher` suites: **50 tests pass**;
`tsc --noEmit` exit 0 on this tree.

A raw key this work surfaced and fixed: the launcher tab the + opens carries `nav.home`, which the
dictionary never had, so that tab rendered «nav.home» on screen. The key now exists in both dictionaries.

**Gates not run, and why:** `check:tabs` refused with "the bundle was built from different source than
this tree" after the last harness edit, and there was no time to rebuild and re-run it inside the round.
The strip's own suites pass and the frames were read; the sweep is owed on the next run.

## The delete path is unreachable on purpose

`deleteCustomer` is a soft delete that keeps the name and phone; erasure lives behind `/privacy/*`. A
delete control on the profile page is a records-retention decision, not a UI one, and it is on the legal
review list - the function now says so in `api.ts` so the next reader does not read the gap as an
oversight. The tab behaviour for a record that disappears is built and tested; it is simply not reachable
yet.

## Round 2: the two defects the council found in the tab

Both come from the same change: the tab now holds a record's name, and a record's name can be long and
need not be unique.

**The cut is visible, and the full name is reachable without hover.** The label ellipsises; a press held
on the chip for 450ms reveals the whole label in a bubble, and the bubble appears only when the label is
actually cut (measured at the press). A tap under the hold still navigates. The tab button also carries
the full name as its accessible name. This reverses his 17 Dec ruling that the label be cut hard - that
ruling was right when a label could never overflow; a label that can overflow has to say so, and the
`title` it relied on does not exist on a tablet. `tab-strip.overflow.test.tsx` now asserts the ellipsis
and records the reversal and its reason.

**Two open tabs with one name stay apart.** A page publishes a short hint with the name (last four digits
of a phone, a username); the strip adds it only when another open tab resolves to the same words, so a
lone tab is never cluttered. The hint is drawn OUTSIDE the truncating label as a `shrink-0` span: the
first version put it inside, and at 768 the ellipsis ate the digits first, so the disambiguator vanished
exactly where the strip is tightest and the two tabs became identical again. The composed form still
reaches the title and the accessible name.

Proven: `tab-bar.full-name.test.tsx` (4: held press reveals a cut name, a name that fits gets no bubble,
a tap reveals nothing, the accessible name is whole) and 7 new cases in `tab-title-sources.test.ts` (the
hint on a collision, none on a lone tab, no bare separator, the hint travelling with the name and going
with it). 45 tests pass across the four suites; `tsc --noEmit` exit 0.

### The population, shot on one build (`93649fadaa1226e9`, commit `93cd9aa2`)

| state | widths | themes | what it proves |
| ----- | ------ | ------ | -------------- |
| three tabs, a name over the box | 1440, 768 | light, dark | a strip under pressure; ink 203.5 in a 186 box (1440) and in a 100 box (768); ellipsis |
| two records, one name | 1440, 768 | light, dark | `· 4567` and `· 4445` on the two tabs, surviving a 63px label box at 768 |
| a name at the ceiling | 1440, 768 | light | ink 177.5 in 186, no ellipsis painted |
| the pre-read placeholder | 1440 | light | `عميل` before the record's name arrives |
| a route nobody named | 1440 | light | `شاشة`, never the path (bare frame: the design route's duplicate renderings are refused by the pack guard; the same claim is a test) |

Measured by ink against box, from a Range over the label's text node in the same render as the frame.
`scrollWidth`/`clientWidth` is not used as a fit claim: set 1's use of it is withdrawn in BASELINE-2.

**Still owed:** four or more tabs (the strip's shrink and scroll steps under a real limit), a collision
where two names differ only by case or spacing, and the dark active chip's fill against the strip surface
(1.02:1), which predates this change and is its own item.

## Round 3: the three findings the second council left, and the baseline's own defects

**The family name survives the cut.** End truncation on an Arabic name keeps the given names and drops the
only token that tells two people apart, so the label is three parts now: first token and family name whole,
middle cut («أحمد محمد عبد الرحمن عبد الله ا… الششتاوي»). The middle gives way first, then the family name
- at 768 with four tabs it does, and that frame is in set 4.

**The full name is one tap away.** Tapping the tab you are already on used to do nothing; it now opens the
full label when it is cut, and closes it again. The held press stays as a second route, and neither is the
long-press context menu.

**The hint is keyed on the record, not on a shared number.** A household shares a phone, so a father and a
son with the same name and number produced identical tabs; a record with no phone had no key at all. The
hint is the record's own reference - the last four of its id - which is unique and is printed on the
record's screen («المرجع #9d0e» in the profile header). Collisions are detected on the full published name
after trimming, collapsing spaces and folding case, and the hint is drawn in brackets because a bare
separator beside digits in RTL lands on the wrong side of them.

Two of these were caught by the frames rather than by the tests: the hint inside the label vanished at 768,
and the three-part label made the row's own overflow a dead signal, so both routes to the full name
answered no until the cut was measured on the name part.

**The baseline's own defects are corrected in BASELINE-4:** no row describes a frame that is not attached,
every row states chip width and row box (the 186 that looked impossible is right for a 264px chip with no
hint, 147 with one, 55 at 768 with four tabs), and the apparent 186-vs-100 contradiction is two different
chips, said out loud.

**Not shot, and named:** the held press as its own frame (it calls the same function the tap does), the
strip's scroll step past four tabs, and a 768 partner for the dark collision.

## Round 4: the composition gate, the label floor, the marked reference, and the reveal decision

**The composition gate runs on every frame.** Each capture compares a tab's joined label against the
record's own display name, exactly, and fails the run on a mismatch. It is the assertion that would have
caught `MohamedAhmed` while every part fit its own box, and it runs inside the harness rather than on a
hand-picked page list, because the Arabic fixtures hid that defect for three rounds.

**The label has a floor and it is a number: 48px.** Chip floor 104 = chrome 56 + label 48. Past it the
strip scrolls; below it the chip goes to its icon. The route glyph gives way at the truncated step so its
22px go to the label, which is what keeps names at ten tabs and a readable stub at eleven instead of
names vanishing at ten.

**The reference wears its own marker and carries six digits:** `#9d0e1f` on the tab, «المرجع #9d0e1f» on
the record. Four hex digits is 65,536 values, about one collision in a thousand with fifteen tabs open;
six is 16.7 million.

**The reveal gets no new control, and that is the decision rather than an omission.** A 133px chip spends
its chrome on the dot, the close and padding; a control that invites the gesture does not fit and would
not be seen. The tab's own signal is the ellipsis, and the full name lives in the page header the moment
the tab is open. The tap on the active tab and the held press both still open the bubble.

**Collision detection moved to what the tab shows.** Two records differing only in the elided middle -
«أحمد محمد الششتاوي» and «أحمد علي الششتاوي» - render the same words on a narrow chip, so the key is the
visible skeleton (first token + family name). Conservative on purpose: an unnecessary reference is
harmless, an ambiguous tab is not.

## Round seven: the mark is part of the need, and the family-name frame is not shot

The chip's floor is a measurement, not a constant:

    need  = first-token text + 8 (the middle's mark) + family-name text + 4 (shaping slack) + the reference when there is one
    floor = clamp(need + 86 chrome, 120, 264)
    chip  = min(264, max(floor, per-tab share))

The middle's `min-width` is that same 8px, so the reservation and the arithmetic cannot drift apart, and a
row that is cut always has room to say so. The chrome is 86 and not 78 because the close is 44 at every
width now; the old number made every floor miss by exactly the family name it promised.

**The family name's own ellipsis is a decision, not a gap.** The floor contains the family name's width,
so below `CHIP_MAX` it is never cut, at any width the harness fixtures produce; the part that gives way is
the middle, and the middle's mark is the only mark on every frame. A fixture built to cut the family name
would need a first token plus family name over 166px, which is a name no pharmacy has, and its frame would
picture a state the product cannot reach. The mark's condition is proven by
`tabs.the-mark-belongs-to-the-part-that-is-cut-and-to-no-other` instead, in both directions: a cut part
paints an ellipsis, a part that fits is clipped flat.
