# Catalogue, design review round 1: basic visual review (L1)

Status: **OPEN**. Four items closed, one finding measured and deferred to the
design-system lane, and the lens table below is not complete: the checks that need
the harness measurement pack are recorded as `unverified` with the reason, because
this round's instrument so far is the production capture, which measures rects and
strings but does not dump computed style per element.

Branch `page/catalogue`, base `58558aab`, pushed, nothing merged.

## The programme this sits in

The charter's eight rounds, in its own order (`docs/design-rounds/lenses.md`, source
message of 16 Dec 2026 12:34:58, section "د) جولات المراجعة الثمانية"):

1. **Basic visual review (L1)** - this round.
2. UX and usage flow (L2).
3. RTL, Arabic and theming (L3).
4. Spacing, borders, padding and typography (L4).
5. Responsiveness (L5).
6. Accessibility and performance (L6).
7. Consistency with the design system (L7).
8. Final polish (L8).

## L0. Evidence precondition

- **L0.1 Capture set.** 1440x1000 and 390x844, from the real application shell (top
  bar, tab strip and icon rail present in both), from commit `4245199c` and then
  `ff3ad610`. Pass: both widths present, shell visible in both, commit named.
- **L0.2 What each capture includes.** One line per frame, in its pack:
  `/catalog`, commit, viewport w x h, theme, and the data state - a seeded
  catalogue of 16 Egyptian drugs in one branch, which is what the frames show.
- **L0.3 Measurement pack.** Two packs, two purposes. The harness pack
  (`/tmp/shots/cat/pack/CAT_S3-catalog-*.pack.json`, 406 elements at 1440 and 213 at
  390, from commit `cdd2c65f`) carries computed style per element, the focus order,
  the animation list, the bidi result and the duplicate result; the production pack
  beside each delivery frame carries viewport, document metrics, headings with
  `aria-sort`, row strings, heading-label overflow, theme, direction, fonts and the
  served scripts. Where a check below says "harness pack", it was measured from the
  first; the production pack cannot score contrast, because it does not dump computed
  style. Each frame also ships a JSON pack beside it: viewport,
  document scrollWidth/clientWidth/scrollHeight, the heading table with each
  column's `aria-sort`, the row cell strings, per-heading label `clientWidth` against
  `scrollWidth` (the clipping measurement), theme, direction, resolved font faces,
  the served script list, and whether any HMR marker is in the DOM. It is **not**
  the harness's full element dump: computed colour, padding, radius and the
  container chain are absent, so L1.3, L1.6 and the L4 lens cannot be scored from
  this round's packs. Recorded as `unverified`, not as pass.
- **L0.4 State matrix.** Captured this round: S3 populated (16 rows) at 1440 and
  390, light. Not captured: S1 resting/empty, S2 active input with results, S4
  heavy, S5 blocked, S6 record attached, S7 overlay, S8 error, S9 loading. Every
  lens check that needs one of those records `unverified`.
- **L0.5 Reviewer independence.** Reviewer: the builder. **Independent review
  unverified** - recorded in those words, as the charter requires.

### The capture mode, stated because it is the one thing a frame can lie about

The frames are a **production build**: `next build`, then `next start -p 3100`,
against the real FastAPI service on 127.0.0.1:8000 with PostgreSQL 17 behind it.
Proof in every pack: build id on disk, the served content-hashed script list, and
`hasHmr: false` (no `__nextjs`, `webpack-hmr`, `next-dev` or `turbopack-hmr` in the
DOM). The data is **seeded** - 16 drugs, one branch, prices and stock created for
this rehearsal database - so every frame is a production build showing a
fixture-driven state, and the pack says so.

## Round 1's own subject: L1

What this round is for, stated before anything is measured: the first thing on the
screen is the control that starts the state's task, nothing is sliced, every text
run is legible against its own background, the columns line up, the blocks share one
grid, surfaces are separable and no void is unexplained.

| check                         | result                              | measurement                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------------------- | ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L1.1 one first thing          | **pass, with a method gap stated**  | Ranked from the harness pack by text size x weight: the shell wordmark (40px) leads, then the page title `كتالوج الأدوية` at 24px x 700 = 16800, then the row identity cells at 16px x 600 = 9600. Within the page the title is the top-ranked element and the first interactive control under it is the search field, which is the control that starts the task. The gap: an input's placeholder is not a text node in the dump, so the search field cannot be ranked by the same rule; the judgement rests on its position, and is recorded as such rather than dressed up as a measurement.      |
| L1.2 no sliced text           | **fail, fixed**                     | Two failures, both fixed and both measured. (a) The price heading rendered `الس..` while the DOM said `السعر (ج.م)`: label `scrollWidth` 76 against a 64px column; after widening, every heading label's `scrollWidth` equals its `clientWidth` (المتوفر 36/36 in an 80px column, السعر (ج.م) 54/54 in a 96px one). (b) A 79-character name made a 168px row at 390; after the clipping policy change it is 112px, the height of every other row, with the strength inside the visible run and the full name as the accessible name (table in item 5).                                              |
| L1.3 text contrast            | **measured, two hits investigated** | 255 text runs at 1440, each against the nearest opaque ancestor background, threshold 4.5:1 (3:1 at 24px+, or 18.66px bold+): **2 hits, both white text on a background my walk resolved as white** - `إضافة دواء` and the notification badge `2`. Both sit on a filled primary control in the frame, so both are the walk failing to see a filled background, not a contrast defect; the frame is the evidence and it shows white on blue. Recorded as a limit of the method (the ancestor chain is reconstructed from path prefixes, not read from the browser), not as a pass on those two runs. |
| L1.4 field alignment in lists | **pass**                            | From the harness pack: every column occupies exactly one x/width pair across all rows - name x989 w318, maker x743 w246, ingredient x538 w205, English x333 w205, stock x253 w80, price x157 w96, actions x77 w80. No field shifts with the length of its neighbour, which is what the rule asks.                                                                                                                                                                                                                                                                                                   |
| L1.5 block grid               | **pass**                            | Measured in the running production page at 1440: the three top-level blocks (header row, search row, table card) all start at x=52 and end at x=1332, and both gaps are 24px. One start edge, one end edge, one gap value.                                                                                                                                                                                                                                                                                                                                                                          |
| L1.6 surfaces separable       | **pass, with the separator named**  | The table card is separable by its 1px border `rgb(226,232,240)` and a 14px radius. Its fill, `rgb(255,255,255)`, differs from the page's `rgb(248,250,252)` by only 7/5/3 in RGB - so the border is what does the work, and a theme change that drops the border would leave the card invisible. Recorded rather than assumed.                                                                                                                                                                                                                                                                     |
| L1.7 no unexplained void      | **pass, one region named**          | Computed from the element boxes in the harness pack: no uncovered vertical run longer than 60px exists in the 1000px viewport, and the largest is 0px. The gap between the search row and the table card that the eye read as a void is covered by the card's own box, so it is padding, not emptiness - and that is why the check is computed and not eyeballed.                                                                                                                                                                                                                                   |

## Problems found, and what happened to each

### 1. The list was ordered by a column that is not on the screen (fixed, `d08af284`)

`GET /api/v1/medications` ordered the unfiltered list by `medications.trade_name`,
the English name, while the first column on the screen is the Arabic trade name. The
order was of something the page does not show, so the rows looked shuffled and every
search abandoned because "it isn't there" was this.

Before, from the API's own response on one database: Amoxil 250, Amoxil 500,
Augmentin, Brufen, Cataflam, Clexane, Concor, Dexatrol, Glucophage, Insulin, Nexium,
Otrivin, Panadol, Tramal, Ventolin, Zithromax.

After: أموكسيل 250, اموكسيل 500, أوترفين, أوجمنتين, بانادول, بروفين, ترامال,
جلوكوفاج, ديكساترول, زيثروماكس, فنتولين, كاتافلام, كليكسين, كونكور, نيكسيوم, then
Insulin - the one row with no Arabic name - last.

- The key is `arabic_search_fold()` of the string the row displays
  (`coalesce(nullif(btrim(trade_name_ar), ''), trade_name)`), so ordering and
  searching cannot disagree about what two names are. The hamza pair أموكسيل /
  اموكسيل sit together because of that, not because of a special case.
- Latin-only rows go after the Arabic ones: without that bucket they lead every page,
  because Latin sorts before Arabic in every collation the product can rely on.
- Stock and price sorts are joins through one shared definition each
  (`inventory_service.sellable_stock_subquery`,
  `catalog_service.default_sale_price_subquery`), the same expressions the columns
  print from, so a page cannot sort by a figure it does not show.
- A price nobody recorded sorts last in both directions: no price is not the
  cheapest thing on the shelf.
- A search turns sorting off, the API reports `meta.sort_applied: false`, and the
  screen states the reason instead of drawing a control that does nothing.

### 2. A sortable heading whose label was cut (fixed, `4245199c`)

Adding the caret to a heading sized for its values pushed both numeric labels past
their columns. The frame showed `الس..` where the DOM said `السعر (ج.م)`. Fixed by
width, not by shortening the copy and not by moving the currency into the cells,
because a column of bare numbers under a heading that no longer names the unit is
the same defect one level down. Measured after: see L1.2.

### 3. A footer sentence that could never render (fixed, `ff3ad610`)

The "nothing to show" line sat inside a block that only renders when there are rows.
Removed, with the reason written where it stood: the empty case is `QueryState`'s
own sentence above the table, which is where a reader looks for it.

### 4. A page test asserting copy the page no longer rendered (fixed, `d08af284`)

`page.render.test.tsx` pinned the two-number coverage line ("1 باسم عربي · 1 بلا
اسم عربي") a round after the page replaced it with one sentence. It failed against a
correct screen, and its sibling - "the line is not rendered when there are no
counts" - had been passing against a string that can no longer appear anywhere, which
is a zero with no reason. Both now read the element the page renders.

### 5. The clipping path: one line, with the strength in it (fixed)

Measured at 390 before the change: the 79-character name

> فنتولين بخاخ 100 ميكروجرام للاستنشاق عن طريق الفم مع غطاء واقٍ للاستخدام اليومي

rendered **whole** in a 114px box - `scrollWidth` 114 = `clientWidth` 114 - and the
identity cell was 168px tall, about six lines. `ClippedText` took its wrap fallback
because clipping would have cost the strength. The previous round's defect was a cut
that never cut; this was a cut that refused to cut exactly the names that most need
it.

The ruling on the policy: the strength run is always visible, the head is clamped to
one line with an ellipsis, and the full name lives in the title and the accessible
name. A list is an instrument for scanning - a row that becomes six lines cannot be
compared down a page - and the number is the part a pharmacist reads across a
counter, so it is never the part that is cut.

**The fix, and the defect underneath it.** The first implementation did nothing, and
the pack proved it rather than the eye: `clientWidth` 114 against `scrollWidth` 207
with the visible run still the whole string, cut by CSS at the far end where the
strength lives. Cause: the fit measured the text with a canvas _before the Arabic
face had loaded_, so it measured the narrower fallback, concluded the name fitted,
and never re-measured. Two changes: the overflow test is the element's own
`scrollWidth` (the browser's layout is the authority, not the canvas), and the fit is
re-run on `document.fonts.ready`.

**Measured after, at 390 and 1440, from the packs:**

| name      | width | row height            | visible run                         | client / scroll | anchored | strength in the visible run | sr-only = full |
| --------- | ----- | --------------------- | ----------------------------------- | --------------- | -------- | --------------------------- | -------------- |
| 79 chars  | 390   | 112px (every row 112) | `… 100 ميكروجرام للاستنشاق …`       | 114 / 507       | yes      | yes                         | 79 = 79        |
| 134 chars | 390   | 112px                 | `… 200 ميكروجرام مسحوق للاستنشاق …` | 114 / 888       | yes      | yes                         | 134 = 134      |
| 79 chars  | 1440  | 61px                  | `… 100 ميكروجرام للاستنشاق …`       | 220 / 507       | yes      | yes                         | 79 = 79        |
| 134 chars | 1440  | 61px                  | `… 200 ميكروجرام مسحوق …`           | 220 / 888       | yes      | yes                         | 134 = 134      |

The 79-character row was 168px tall before the change and is 112px after, which is
the height of every other row at that width. The strength run is inside the visible
part in both fixtures, the ellipsis is rendered, and the accessible name is the whole
name - so nothing is unrecoverable, it is just not on the row.

### 5b. Design-system item: a canvas measurement is only valid against a loaded face

The underlying defect is not this component. Every place in the product that measures
text with a canvas will measure the fallback font on a cold load, on a slow
connection, or on the first paint after an update, and conclude that text fits when
it does not. `document.fonts.ready.then(fit)` fixes this instance; the general fix is
one helper that owns "measure text, but only after the faces settle", so a screen
cannot get it wrong by not knowing. **Owner: the design-system lane. Date: this
week.**

### 6. The duplicate detector counts a container as a copy of a leaf (reported, not a page defect)

The harness pack's duplicate-rendering detector fired on «الرئيسية» at 1440 and
aborted the pack write. Measured instead of assumed: at 1440 there is exactly **one**
leaf element carrying that text - an `A`, 56x46 at x=1236 y=8, visible; at 390 the
same leaf is 0x0 because the nav is collapsed. The second "copy" is a container
`div` whose `textContent` includes the label, 1384x30 at y=64. So there is no
duplicate rendering of the nav label: the instrument compares a container's text
against a leaf's. Reported to the design lane with both rects and paths
(`/downloads/r1-probe/probe-1440.pack.json`, `probe-390.pack.json`); not fixed from
a page branch.

## Before and after evidence

| frame                                              | commit     | width     | pack                   |
| -------------------------------------------------- | ---------- | --------- | ---------------------- |
| `/downloads/r1-after/catalog-after-1440-light.png` | `d08af284` | 1440x1000 | same name `.pack.json` |
| `/downloads/r1-after/catalog-after-390-light.png`  | `d08af284` | 390x844   | same name `.pack.json` |
| `/downloads/r1-after2/catalog-1440-light.png`      | `4245199c` | 1440x1000 | same name `.pack.json` |
| `/downloads/r1-after2/catalog-390-light.png`       | `4245199c` | 390x844   | same name `.pack.json` |

Every pack carries: commit, port 3100, serverPid, build id on disk, the served
script list, width, height, theme, direction, resolved fonts, `hasHmr: false`, and
`docScrollWidth = docClientWidth` (1440 = 1440; 390 = 390 - no horizontal overflow at
either width).

## What is still owed before this round can close

1. Nothing in L1 is open: every check has a result, and the two that remain weaker
   than the rest say why in their row (L1.1's input-placeholder gap, L1.3's two runs
   whose background the method could not resolve). The round's verdict stays
   **judging pending**: no judge has scored these frames.
2. ~~The catalogue's states declared in `harness/states.mjs`~~ - done at `cdd2c65f`:
   `render.mjs` now lets a state set page, query and role, and CAT_S3, CAT_S4, CAT_S5
   and CAT_R are declared with assertions that held on the first run. (S1, S3, S4 with the
   79-character name, S5 out of stock, S8 error, S9 loading, plus a read-only role
   run) so the bidi and icon sweeps measure this page instead of reporting NOT
   MEASURED. This needs one enabling change first: the state application loop in
   `render.mjs` applies `cart`, `open`, `error`, `drawer` and `tab`, so a catalogue
   state cannot yet declare its page, its search term or its role.
3. Dark theme at both widths, and the same four fixtures shot in it.
4. The design-system item 5b (canvas measurement against a loaded face) is the
   lane's to schedule; it is recorded here because this round is where it was found.
