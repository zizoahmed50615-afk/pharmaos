# Reports: eight review rounds

The page is `/reports`, "التقارير". Charter: `docs/design-rounds/lenses.md` (eight lenses, the
L0 evidence precondition, the result vocabulary). Evidence: the render harness, its measurement
pack, and the state matrix declared in `harness/states.mjs` (R1-R9).

## What was true before round one, and had to be fixed first

The reports fixtures were fixed payloads. `/api/v1/reports/sales` answered 2026-12-01..16
whatever the query said, so the page's default range (today..today) rendered beside a
sixteen-day chart and a sixteen-day total. A review spent a night on that disagreement before
the API source settled it: `reporting_service.py` bounds the trend on the requested half-open
local-day window, so a one-day range returns one bucket, and the mismatch was the instrument's.

`harness/reports-data.ts` now computes every figure from the requested
`date_from`/`date_to`/`granularity`, with the API's own arithmetic read off the service:
`net_sales = gross_sales - refunds_total` (discounts are inside a VAT-inclusive gross),
`avg_invoice = gross_sales / invoice_count`, the parts of each breakdown sum to the whole, a
week starts on Saturday, and a bucket label is a local DATE for every granularity. Five
endpoints that had no fixture at all - stock-level, valuation, movement, expiry-waste,
customers/analytics - answer too.

`src/lib/reports-fixture-arithmetic.test.ts` asserts each identity over four windows and fails
when one figure moves alone (CONTRACT.md, adding a page, rule 3). It caught one on the first
run: three rounded customer shares plus a walk-in remainder derived from the unrounded sum left
the table a cent away from the total printed above it.

## The state matrix (charter L0.4)

Declared in `harness/states.mjs`, each with the parameters it needs and an assertion that must
hold before the shutter. A state that fails its assertion is not shot.

| state | what it is                                     | parameters            | assertion                                                        |
| ----- | ---------------------------------------------- | --------------------- | ---------------------------------------------------------------- |
| R1    | resting, today..today - one bucket             | tab=sales             | h1, six tiles by label, one chart surface, axis ticks present    |
| R3    | the window a person chooses: 30 days           | tab=sales, range=30   | >=5 short-date ticks, no 4-digit year in a tick, two money tiles |
| R4    | heavy: 20 top items, a name over 60 characters | range=30, query=heavy | 20 rows, longest cell >= 60 characters                           |
| R5    | the inventory tab                              | tab=inventory         | >=6 rows, the low/out switch present, both statuses on screen    |
| R6    | a pharmacist (reports.inventory only)          | role=pharmacist       | the report strip has one tab, المخزون, and no money tab          |
| R7    | a role with no report permission               | role=viewer           | the permission sentence, zero tabs                               |
| R8    | the report request answers 500                 | query=error           | the state as it IS (see round 1, finding 6)                      |
| R9    | a request that never answers                   | query=loading         | a spinner and no empty-range sentence                            |

`render.mjs`'s state mechanism now maps `query`, `range` and `role` as well as cart, open,
error, drawer and tab: without that a reports state could not be declared at all, which is how
this page had a default state only and a NOT MEASURED row in the sweep.

---

## Round 1: المراجعة البصرية الأساسية (basic visual review)

**L0.1 Capture set.** Two widths, both themes, from the real shell, from one named commit.
Light 1440 and 390: `/downloads/R1-reports-{desktop,narrow}-light.png`,
`/downloads/R3-reports-range30-{desktop,narrow}-light.png`. Dark 1440 and 390:
`/downloads/reports-range30-{desktop,narrow}-dark.png`. All at commit `aedd67f2` (before) and
`387ff850` (state matrix). Stamp carries the commit; packs sit beside the frames.

**L0.2 What each capture includes.** Route `/reports`; shell present (top bar, open-tab strip,
icon rail); 1440x1000 and 390x844; light and dark; data state per the matrix above. The fixture
answers the requested window, so the KPI row, the chart and the tables describe ONE period.

**L0.3 Measurement pack.** Written per frame (`HARNESS_PACK`): viewport, document metrics,
375 elements with rects and computed style, focus order, animations, bidi result, duplicates.
Fields the pack does not emit - per-element scroll extents, LCP/CLS - are recorded as
unverified below, not filled in.

**L0.4 State matrix.** R1, R3, R4, R5, R6, R7, R8, R9 captured at 1440; R1 and R3 at 390 as
well. R4/R5/R6/R7/R8/R9 at 390 are not captured this round and are recorded as unverified.

**L0.5 Reviewer independence.** Independent review unverified: this round is a local pass by
the builder. The frames are named so a separate reviewer can be given them blind.

### Checks

| check                    | measure                                                 | result                                                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------------ | ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L1.1 one first thing     | ranking by font-size x weight and by filled area        | **not-applicable, with the reason**: the top-ranked element by text weight on this screen is its own report title and the KPI figures (24px/700) - a report's primary task is reading, not starting a state - and the first control in reading order is the period filter at the head of the content. The lens is written for an action screen; scoring it here would penalise the page for being a report. |
| L1.2 no sliced text      | ink rects per text node against every clipping ancestor | **pass.** Two candidates survived the first pass and both were read at 4-5x and are not cut: a sidebar nav label (2px of Arabic overshoot outside its line box, glyphs intact) and the chart's top tick «18,000» (fully drawn inside the plot). Zero clipped nodes after excluding the scrolling shell - which clips by definition and reveals on scroll - and allowing 2.5px of Arabic overshoot at 12px.  |
| L1.3 contrast            | per-run ratio against the nearest opaque background     | **pass**, re-run on the four captures of this round: zero failures at the lens thresholds (4.5:1, or 3:1 at 24px and above).                                                                                                                                                                                                                                                                                |
| L1.4 field alignment     | same field, same x-range per table                      | **pass**: zero misaligned columns in either table at either width. The payment split (3 rows) and the top items (9 rows) each hold their column edges exactly.                                                                                                                                                                                                                                              |
| L1.5 block grid          | one start edge, one end edge, gaps from the scale       | **pass at 1440**: every page-level card sits at x 116..1268, one pair. At 390 there are two pairs, 24..366 and 49..341 - the second is the dashed empty-state box inset by the card's own padding, not a second card grid.                                                                                                                                                                                  |
| L1.6 surfaces separable  | colour delta across every card boundary                 | **pass, with the numbers recorded**: card --panel #ffffff on page #f8fafc is a delta of 1.05:1, so the separation is carried entirely by the --border #e2e8f0 line at 1.23:1 against the card. Both are identifiable at 100% zoom in every frame, but a border that subtle is one theme tweak away from disappearing, and that number belongs to the palette item with L3.7.                                |
| L1.7 no unexplained void | contentless region against viewport area                | **pass**: the last card ends 24px above the end of the page at 1440 and 0px at 390 - the page ends where its content ends, and no viewport-sized region inside the page is empty.                                                                                                                                                                                                                           |

**What the round found.** No new defect on the page itself: rounds 1-3 closed the ones L1 would have
caught, and this round's job was to measure that rather than assert it. Two numbers are carried
forward as evidence for the palette item: card separation at 1.05:1 with a 1.23:1 border, and the
nine display runs whose ink sits 2-3px outside their line box without being cut - the letter of
L3.3's clearance rule, not its intent, and a typography decision rather than a page fix.

--- | --- | --- |
| L1.1 one first thing | pass | By the charter's rule (text: size x weight; fills: area) the six KPI figures rank first at 24px/700, tied with the page title. On a report screen the figures ARE the answer, and the title shares their weight rather than exceeding it. |
| L1.2 no sliced text | pass | 5 leaf nodes extend below the scrolling `main` (the tables below the fold); zero are clipped by an `overflow: hidden` ancestor. Nothing is cut. |
| L1.3 text contrast | pass | 149 text runs at 1440 light and 110 at 390 light measured against the nearest opaque ancestor; 0 below 4.5:1 (3:1 above 24px). Dark theme measured the same way: 0 failures. |
| L1.4 same field, same position | **fail, fixed** | The six KPI cards shared a row and not a baseline: two labels wrap ("صافي المبيعات (شامل الضريبة) (ج.م)", label box h=38) and their values sat at y=450 while the four one-line cards sat at y=431 - 19px apart, one component, one row. Fixed by reserving two lines (`min-h-10`); after: all six at y=452. |
| L1.5 block grid | pass | Cards, the chart and the tables share one start edge (x=141) and one end edge (x=1243) at 1440, ±1px; gaps come from 24px (space-y-6). |
| L1.6 surfaces separable | pass | One border colour (rgb(226,232,240)) on 15 containers, one shadow, cards on `--panel` over the page; the overlay case is covered in round 7 with the drawer. |
| L1.7 no unexplained void | pass | At 1440 the content fills the scrolling main (scrollHeight > viewport); the only large empty region is R8's, which is a finding below rather than a layout choice. |
| L8.4 one number format (money) | **fail, fixed** | Three notations on one card: KPI `25,403.40` with the currency in the label; the top-items column `4521.81` (no grouping, no currency); the chart's y axis `1600`; the chart's x axis `2026-11-19`. Fixed: the column goes through `formatMoney` with the currency in its header, axis ticks through `formatCount`, buckets through a new `formatBucketDate`, tooltips through `formatMoney`. After: `1,600` on the axis, `4,521.81 ج.م` in the column, `20/11` on the ticks. |
| L3.6 no literal colours | **fail, fixed** | The only literal colour on the page was Recharts' own tooltip border, `#cccccc` (rgb(204,204,204)), measured on the tooltip wrapper. Fixed: the tooltip is a token box (`--panel`, `--border`, `--radius-md`). After: 0 literal colours. |
| L5.3 nothing collapses (390) | **fail, fixed** | At 390 the fifth report tab was off-screen: العملاء measured x=-44 inside a 342px scroller, with no affordance saying a report was out of sight. Fixed by wrapping the strip (`Tabs` takes a className); after, العملاء sits at x=290 on a second row and all five are visible. |
| L4.4 bounded type scale | **fail, deferred** | Six sizes (11/12/14/16/24px, plus the 68px SVG brand mark which is not page type) and four weights (400 body, 500 labels and item names, 600 card headings, 700 figures and title) against a limit of three weights. Every one of the four comes from a shared primitive (`Label`, `Card` headings, table `font-medium`), so reducing it is an app-wide design-system decision, not a reports one. Owner: design-system lane. Date: open. |
| L5.5 fills the viewport, or says why | **RETIRED, not pending** | The page scrolls inside the shell's `main` (h=906 at 1440), so the document reports scrollHeight == viewport; the pack does not carry per-element scroll extents. Retired 24 Dec rather than left waiting for a probe: the question this row asks cannot be answered from the pack, and the pack is the instrument the rounds are measured with. The row stays visible so nobody reads its absence as a pass. |

### Problems found, and what happened to each

1. **Three periods on one screen** - the fixture, fixed at `d5081492` before any review. Not a
   product defect, and the reason the round could start at all.
2. **Six tiles, two baselines** (L1.4) - fixed, `aedd67f2`.
3. **The top-items revenue column printed the API's string** (L8.4) - fixed, same commit. This
   is the class the money gate cannot see: `revenue` is not in its money-segment list, so
   `{row.revenue}` passes the guard and lands as `4521.81` beside a column of `15,750.11 ج.م`.
4. **The charts were a formatting blind spot** (L8.4, L3.6) - fixed, same commit. An axis tick
   is a library config value, not a JSX text position, so every tick, bucket label and tooltip
   value escaped both the money gate and the date rule. Worth writing down where the next
   person adding a chart will read it: `tickFormatter`, `labelFormatter` and a tooltip's
   `formatter` are screen text, and nothing in the guard suite reads them.
5. **Two more raw renders of the class the app fixed at 27e2833** (L8.4) - the customers table
   printed the last purchase as `2026-12-18` and net spend as a bare string; the profit tab's
   cost and profit columns were bare too. Fixed, same commit.
6. **A failed request is rendered as an empty range** (L7.7, L2.7) - **open, round 2's first
   item.** `R8` (the report endpoint answering 500) renders "لا بيانات في هذا المدى" and
   "وسّع المدى أو غيّر الفرع؛ لا توجد حركة مسجّلة فيه" - a statement that the branch sold
   nothing, when the truth is that the request failed. The app already has the answer:
   `QueryState` exists in `packages/ui` and its own comment says a network failure must never
   look like no-data. The reports page bypasses it with its own `isLoading ? ... : data ? ...
: empty` ternary in all five tabs. Deferred to round 2 with the frame in hand rather than
   half-applied at the end of a run. Owner: this lane. Date: round 2.
7. **Four weights against a limit of three** (L4.4) - deferred, owner design-system lane.

### Deferrals

- L4.4 weights: app-wide, shared primitives. Owner design-system lane, no date.
- L5.5 viewport fill: RETIRED (24 Dec), not pending. The extent query needs per-element scroll extents the pack does not carry, so it is a question no probe in this pipeline can answer; keeping it in the queue made the queue look like work in progress. The row above says RETIRED, and a retired question is not a pass.

### What the round does not cover

The inventory tab's three sub-tabs were captured only at their resting state (R5); the
customers and suppliers tabs were not captured at all this round. Both are round 2's, whose
lens is the flow rather than the picture.

---

## Round 2: تجربة المستخدم وتدفق الاستخدام (UX and usage flow) - in progress

Closed so far: the failed-request state, and the tick question that was raised against round 1.

### 1. A failed request said the range was empty (closed, `ee1f8f0e`)

The frame `/downloads/R8-reports-error-desktop-light.png` at commit `aedd67f2` read "لا بيانات في
هذا المدى - وسّع المدى أو غيّر الفرع؛ لا توجد حركة مسجّلة فيه" while the report endpoint was
answering 500. That is a sentence about the branch's trade, produced by a network failure: a
pharmacist would widen the range or switch branches, and conclude the pharmacy sold nothing.

The page had its own `isLoading ? ... : data ? ... : empty` ternary in all seven report bodies.
The three inventory sub-tabs were one step further along the same defect: they had **no empty
branch at all**, so a failed request rendered nothing - not a wrong sentence, no sentence.

One change, not seven: every body now goes through `QueryState` from `packages/ui`, whose error
branch is a sentence plus a retry and whose empty branch IS `EmptyState` with the copy the page
already used. The three sub-tabs gain both branches. `QueryState` expressed everything these
tabs needed, so no shared-component change was required.

After, measured on R8 at both widths: the error sentence "تعذر إتمام العملية. تأكد أن برنامج
الصيدلية يعمل على هذا الجهاز، ثم أعد المحاولة" with an "إعادة المحاولة" control, and no
empty-range copy. R9 still shows a spinner and no empty copy; R1 and R5 render their data as
before. The assertion in `states.mjs` now holds the fix rather than recording the defect.

### 2. The top y-axis tick: not a defect (closed, measured)

Raised from the 1440 frame as "1,600 sits right on the plot's top edge - is it clipped?". Measured
from the pack at `aedd67f2`:

- the label: x=198 y=589 w=30 h=23 (box y 589..612);
- its axis group: x=198 y=589 w=30 h=235 - the label is at the top of the group, 0px inside;
- the chart wrapper and the SVG: x=141 y=592 w=1102 h=256 - the label's box starts 3px above the
  wrapper's top edge;
- the plot area: x=206 y=597 w=1032 h=216 - the label's centre (y=600.5) is on the top gridline;
- every ancestor on that chain reports `overflow: visible`.

So it is drawn, centred on the top gridline, overhanging its container by 3px, and nothing clips
it. Closed as not a defect. If it should not overhang, that is a chart margin (`top: 8`), which is
a taste decision for the polish round, not a fix.

### Open for this round

- **Empty and error are two treatments in one region** (raised by main, owner: round 7 - visual
  consistency). The empty state draws inside a dashed bordered box; the error draws as bare red
  text with a button under it, in the same white area. Same region, two treatments, and the error
  is the state a worried person meets.
- The L2 checks themselves: entry in the first viewport, reading order = DOM = tab order, state
  distinctness, effect in sight for a filter change, guards, one verb one meaning, honest
  availability, reach at 390. The customers and suppliers tabs have no capture yet (R5 covers the
  inventory tab only); R4-R9 at 390 and in dark are not captured.

## Production frames: where that attempt stopped

The delivery frames must come from a production build (`next build` + `next start -p 3100`) talking
to the rehearsal API, not from the harness. Attempted this run, in this box:

1. PostgreSQL stood up on 127.0.0.1:55432 from the `pgserver` package's bundled binaries
   (**PostgreSQL 16.2**, not the 17.12 the catalogue lane used), database `pharmaos` created,
   trust auth on loopback.
2. The API's dependencies installed with `uv` (Python 3.12.16, 49 packages).
3. `apps/api/scripts/gate-api-migrate.py` **failed on the first migration**:
   `extension "pgcrypto" is not available`, and the same for `pg_trgm` and `fuzzystrmatch` - the
   bundled PostgreSQL ships only `plpgsql` and `vector` in `share/postgresql/extension`, with no
   contrib modules and no `lib/*.so` for them.

So the blocker is a PostgreSQL build with contrib, not the product: the three extensions are
required by `20260711000100_extensions.sql`, `20261020000100_fuzzystrmatch_arabic_search.sql` and
the audit hash chain. Next attempt, in order of preference: the catalogue lane's PG 17.12 binaries
if they are reachable from this box; otherwise build `pgcrypto`, `pg_trgm` and `fuzzystrmatch`
against 16.2 from the matching source tree (the stock lane did exactly this for its own run).

### Update: the database is up, the API answers, the device keys are the next wall

Same run, continuing the attempt above. What worked, in order:

1. `pgserver`'s bundled PostgreSQL 16.2 on 127.0.0.1:55432, trust auth on loopback, database
   `pharmaos` owned by role `pharmaos`.
2. The contrib modules the bundled build omits were built from the matching source tree
   (`postgresql-16.2.tar.bz2`, `./configure --without-readline --without-zlib --without-icu
--without-openssl`, then `make -C contrib/pg_trgm install` and `contrib/fuzzystrmatch`).
   **pgcrypto cannot be built here**: PG 16's pgcrypto requires OpenSSL headers, and this box has
   none. A stand-in extension was installed instead - `pgcrypto.control` plus a SQL body defining
   `digest(bytea,text)` and `digest(text,text)` from the server's own `sha224/256/384/512` and
   `md5`. That is sound for this product because no migration calls `digest()`: the only use of
   pgcrypto is `gen_random_uuid()`, built in since PG 13. **The stand-in is an instrument, not a
   product change, and it lives outside the repo.**
3. `apps/api/scripts/gate-api-migrate.py`: **applied 60, skipped 82, on disk 142** - the schema is
   fully migrated on this database.
4. `uvicorn pharmaos_api.main:app` on 127.0.0.1:8000 starts and serves. `/health` answers
   `E-LIC-009 - Device security keys are unavailable - restore the device keys before activating`,
   which is the licence/devices step the catalogue lane's recipe covers next (device keys, licence
   activation against the box's HWID, admin bootstrap). No OS keyring is available in this box,
   which is where that step has to look first.

So the remaining work for the first production frame is: device keys and licence activation, the
admin bootstrap, `next build` with `PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000`, `next start
-p 3100`, and the capture at 390 and 1440 in both themes with build disk=served, commit, port and
pid in the pack.

## Judging: pending on every round, and why

The council cannot be dispatched in this deployment: `node scripts/council.mjs judges` answers
"delegate-skills is not installed, so this machine has no judges to call", in every box. So no
round carries a verdict. Round 1's own work closed; its judgement does not.

What exists for the moment judges do:

- **The frozen brief**: `.hillclimb/council/brief.md`, in the skill's template shape. Five criteria
  with a one-line definition of success each, chosen from this screen's own failures:
  `truthfulness` (the period on the filter is the period the tiles, the chart and the tables
  describe, and every total equals the arithmetic that produced it), `money-notation` (grouped,
  two decimals, the currency stated once per column or tile, axes and tooltips included),
  `reach` (the report a person came for is visible at 1440 and 390, tabs included, and visual,
  DOM and tab order agree), `states` (loading, empty and failed are three different sentences and
  the failed one offers a retry), `legibility` (one baseline across a row of tiles, aligned
  columns, contrast in both themes). The owner's complaints are quoted in the brief in his words,
  including his own correction of the filter-versus-chart item.
- **Settled decisions** the brief tells a judge not to deduct for: currency in the label rather
  than beside the figure, one period governing the whole screen, short dates on the axis and the
  full date in the tooltip, tabs that wrap rather than scroll out of sight, and the RTL layout
  itself.
- **Blind evidence**: `/tmp/hillclimb-evidence/r1-2026-12-18/` holds A, B, C and D with a neutral
  `manifest.json` (state, language, theme, viewport - no commit, no version, no ordering). The
  label-to-capture mapping is in `/tmp/hillclimb-evidence/private-mapping.md`, outside the evidence
  folder. `.hillclimb/` and the evidence are out of version control, as the skill requires.
- **The gates the skill asks for** run before every review and never instead of it: typecheck,
  check:money, check:format, check:bidi-isolation, check:tokens, check:tables, check:labels, the bidi and
  raw-key sweeps that ride every capture pass, and the state assertions that refuse to shoot a
  frame whose state is not on screen.

The builder does not score its own screen, and a green gate suite is not a good screen. Every round
entry above is therefore marked **judging pending**.

### 3. The two tabs that had no capture (closed as coverage, one question open)

R10 (customers) and R11 (suppliers) are now declared states with assertions and captured at 1440
and 390, light. Reading the customers frame at `1d8e6dd4`:

- the arithmetic holds on screen: 25,346.45 net over 4 rows, and the average tile reads 6,336.61,
  which is that division;
- money carries its currency in the column header ("صافي الإنفاق (ج.م)") and the cells are bare and
  grouped, which is the house shape;
- the last-purchase column reads "18 ديسمبر 2026", through the formatter, not "2026-12-18";
- the walk-in row (no name) sits in the same table with the largest spend, 18,233.49, and 0 loyalty
  points.

**Open question, and it is a fixture question before it is a product question:** that walk-in row
counts toward "العملاء النشطون" (4). The row exists because my fixture put a null-name remainder
row in `customers`, not because the API was read on this point. The API's own customer-analytics
query must be read before this is called product behaviour - the same class of mistake the sales
fixture made, one screen over. Until it is read, the tile's definition is unverified.

## Round 2 - the independent review, ten findings, closed

**Judging: PENDING.** The council cannot be dispatched from this box (no delegate-skills), and this
lane does not score its own screen. The frames below are evidence for a judge, not a verdict.

### What was reviewed

The screen was reviewed by an agent that did not build it, blind, against the frozen brief: four
frames (sales 30d at 1440 light, 390 light, 1440 dark, and the failed state) with no mapping. It
returned ten findings and a critique of the brief itself. The critique was right and the brief is
rewritten: seven criteria, every band defined, and the three criteria that could not be scored as
written split or restated (docs/design-rounds/brief.md, c8ab3a55).

### Closed, with the commit that closed each

| #   | Finding                                                      | Closed by                                                                                                                                                                                                    |
| --- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------- | ------------------------ |
| 1   | A theme appeared to change the data (frame C)                | Not a defect: the series is identical in both themes (line path ends at the same x in A and C). Recorded and withdrawn.                                                                                      |
| 1.5 | The default range drew one bucket and read as a dot          | `2a3500ed` - opens on the last 30 days, period stays on the filter, a one-bucket series is a deliberate point                                                                                                |
| 2   | Both breakdown tables entirely below the fold at 1440        | `ebf78d73` - chart 8/12, the two split cards beside it, both above the fold; at 390 both tables become one entry per line                                                                                    |
| 3   | The top y-axis tick read as a corrupted glyph                | `3b121b37` - the chart is a coordinate space: the SVG inherited `direction: rtl` and anchored tick text under the axis line. `dir="ltr"` on the wrapper is the fix; `tickMargin` alone was never going to be |
| 4   | Month-first dates in the filter                              | `2a3500ed`, `0f039561`, `6029c562` - a controlled DD/MM field (`DayFirstDateInput`), the axis date formatter strips the RLM that made an LTR tick read `2011/`, and a pasted ISO date is read as ISO         |
| 5   | Frame D's error copy cannot be followed on a phone           | `5b24fa13` - E-SYS-001 now asks for what a person can do on either device: check the connection, retry, tell the administrator                                                                               |
| 6   | The average is gross-based and sits after the returns figure | `2a3500ed` - labelled «متوسط الفاتورة قبل المرتجعات», because the API divides gross by count                                                                                                                 |
| 7   | Light-theme captions at ~4.2:1                               | `db0a5fe2` - the axis token was the element: #64748b is 4.76:1 on white and 4.4-4.6 on the card, which is the number the review saw. One step darker (#5b6675, 5.8:1) clears AA and stays subordinate        |
| 8   | Frame B's filter card took almost a full screen              | `ebf78d73` - two columns at narrow: from                                                                                                                                                                     | to, then grouping | CSV. Card 250px -> 150px |
| 9   | Loading and empty were in no frame; empty showed six zeros   | `5b24fa13` - the API answers a zeroed report rather than nothing, so `!data` never fired; no invoices, no gross and no refunds is the empty state now, and its sentence names the period                     |
| 10  | Nobody had seen a three-column Arabic table at 390           | `ebf78d73` - both tables render as one entry per line on a phone                                                                                                                                             |

Also closed from the production frames, outside the reviewer's list: the tab strip wrapped at 390
and orphaned «العملاء»; it scrolls now, with the selected tab kept in view (`ebf78d73`).

### Frames

Production build, `next build` id **hCxJExyPswSN3YFlm-zX3c8ab3a55**, commit **c8ab3a55**, served by
`next start -p 3100` (pid 41840 for the light pair; the dark pair ran on a fresh server after the
sandbox reaped the first, same build id). API in development mode, devkey store, real licence,
branch «صيدلية النور», 213 invoices over 31 days.

- `/downloads/prod2-reports-1440-light.png`
- `/downloads/prod2-reports-1440-dark.png`
- `/downloads/prod2-reports-390-light.png`
- `/downloads/prod2-reports-390-dark.png`

States, captured on the harness against the same commit: empty at 390 (dated sentence, no tiles),
failed at 390 (new sentence plus retry), loading (spinner, no empty sentence).

### Two instrument lessons, in this lane's own words

1. **Headless Chromium is the instrument that lies about native date segments.** It draws
   `<input type="date">` in en-US whatever the element's `lang` says, so no frame could settle
   whether the field was right. A fix that removes the browser's part in the decision is worth more
   than a fix that argues with the instrument - hence a controlled field whose display is ours.
2. **A colour read off a screenshot is a guess about which pixel is a glyph.** I reported the axis
   labels at 2.12:1 and chased a selector for three attempts; one `getComputedStyle` call on the
   built page showed `<text fill="var(--chart-axis)">` computing to rgb(100,116,139) - the labels
   had always been 4.76:1 and the pixel I sampled was a gridline. The finding was real; my
   measurement was not.

### Open, not closed

- The inner empty states inside a report body (the refund split, the top-items table) still say the
  plain «لا بيانات في هذا المدى»; only the report-level empty state names the period.
- The same date-field defect exists on the other five screens that still use the native input; the
  component is offered as a standalone patch for the design lane to make shared, with reports as
  its first caller.

## Round 3 - L3 RTL, Arabic and theming

**Criteria frozen before the first capture**, at 21:41 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L3.1-L3.7, with these thresholds and nothing added after a frame was
seen: contrast 4.5:1 for text under 24px (L1.3's rule, applied to every run in both themes); Arabic
line-height at least 1.5 with 1px ink clearance top and bottom; every colour resolving to a token;
state colours at 3:1 pairwise. A check whose evidence is missing is recorded `unverified`, never
`pass`.

| check                              | measure                                                                                                   | result                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L3.1 direction and physical insets | document dir; every absolutely or fixed positioned element's inset properties against the RTL expectation | **pass** on direction (`dir="rtl"`, read from the DOM in all four captures). **not-applicable** on insets for the page's own blocks - it declares no absolute or fixed positioning. Four positioned elements exist at 1440 and three at 390, all inside the shell (rail and its badges), none in the report body.                                                                                                                                                                                                                                                                                                                                                                           |
| L3.2 mixed runs                    | digits, currency, Latin codes: the rendered run order per string                                          | **pass** at 3x in both themes: «تصدير CSV» keeps the Latin run after the Arabic word and not detached; «إجمالي المرتجعات (ج.م)» keeps the currency inside its parenthesis on the correct side; «18/12/2026» and «19/11/2026» read day-first with separators in place; «PharmaOS» renders as one Latin run.                                                                                                                                                                                                                                                                                                                                                                                  |
| L3.3 Arabic type                   | resolved font family; line-height ratio; ink clearance                                                    | **pass** on family: the resolved family is **Cairo Variable** for 103 of 105 text runs in every capture (Inter for the two Latin brand runs), so Arabic is not falling back. **pass** on body line-height: no run under 1.5 except seven display runs at 1.33 (the h1 and the six KPI figures, 24px), which are display sizes, not body text. **unverified** on ink clearance: the pack's ink box is a range rect against the element box, which is not the ink box for inline text - it reports negative values for wrapped strings and for the shell's own labels, so it cannot answer the check either way. No clipped descender or diacritic was visible at 3-4x in any sampled string. |
| L3.4 diacritics at text-xs         | every string at text-xs or below read back at 3x                                                          | **pass** for every visible string at 12px and below in the four captures (captions, tabs, filter labels, axis ticks). Three rendered strings carry harakat at all: «وسّع المدى أو غيّر الفرع؛ لا توجد حركة مسجلة فيه.» (14px, empty state), «الأصناف الأعلى مبيعاً» (14px, below the fold at 1440) and «قريبًا» (a 1x1 hidden label). The first was read at 3x in the empty-state frame and reads as its words; none is a one-word label carrying a diacritic it does not need.                                                                                                                                                                                                             |
| L3.5 theme parity                  | L1.3 and L1.5 re-run in dark                                                                              | **pass.** Contrast was computed per text run against its nearest opaque background from the pack, in all four captures, at the lens thresholds (4.5:1, or 3:1 at 24px and above, or 18.66px bold and above): **zero failures in 1440 light, 1440 dark, 390 light and 390 dark** (105, 105, 88 and 88 runs).                                                                                                                                                                                                                                                                                                                                                                                 |
| L3.6 no literal colours            | every computed colour mapped to a token, or recorded as a literal                                         | **pass.** Nine to ten distinct computed colours per capture; every one matches a token value in the stylesheet's custom properties. One value, `#ffffff`, appears unmatched in the light captures only because the sweep's token map is collapsed across themes and holds the dark values - it is `--panel` in light. No literal colour in the report body.                                                                                                                                                                                                                                                                                                                                 |
| L3.7 state colours                 | pairwise ratios for success, warning, danger, info against neutral and each other                         | **fail, deferred with an owner.** No pair reaches 3:1, in normal vision or under a Viénot deuteranopia simulation: success/warning 1.03 (1.13 simulated), danger/info 1.07 (1.63), info/warning 1.62 (1.02 simulated), success/neutral 2.30, danger/neutral 1.57.                                                                                                                                                                                                                                                                                                                                                                                                                           |

**L3.7 as the round's one finding, deferred rather than fixed.** Those five pairs are the argument for
the palette change and are recorded exactly as measured. Changing `--success`/`--warning`/`--info`
repaints every screen in the product, which is the design lane's decision: owner the design lane,
dated 18 Dec 2026, reason recorded here. On this page it is survivable because the only state colour
in use is danger on the refunds figure, and that figure carries its own label, so no meaning rests
on hue alone. Per the charter a round may close with a documented deferral.

**L0 evidence precondition**

- L0.1 Capture set: production build (`next build` id **6-C7HI8ATv347BUGQkiOwb8a2805d**), served by
  `next start -p 3100`, commit **b8a2805d**, at 1440x1000 and 390x844 in both themes, the real
  application shell (top bar and rail present in every frame), captured as **scroll pairs**: the
  shell scrolls inside itself, so the page is photographed in overlapping frames down its own
  scroll container and between them they hold the whole screen. 1440: two frames per theme
  (`r3s-1440-light-p1of2`, `-p2of2`, and the dark pair). 390: five frames per theme
  (`r3s-390-light-p1of5` ... `-p5of5`, and the dark set), because the phone page is 2,368px tall.
  Nothing sits only on a seam: each frame starts 62% of a viewport below the last.
- L0.2 One line per capture: `/reports?tab=sales`, commit b8a2805d, 1440x1000 light (2 frames),
  1440x1000 dark (2), 390x844 light (5), 390x844 dark (5); state S3, populated - branch
  «صيدلية النور», 204 invoices over the 30-day window, gross 226,477.12, tax 27,813.07, refunds 0.00.

  A single expanded-container "full page" capture was tried first and **rejected**: setting the
  scroll containers to auto height collapses the chart's responsive container, and the frame came
  back with the curve missing - a picture that lies about the screen. The scroll pairs keep the
  chart intact, which is why the capture set is frames rather than one tall image.

- L0.3 Measurement pack: written beside each capture as `r3s-<width>-<theme>.json` from the same
  page instance - every text run with its computed colour, background, family, size, weight,
  line-height and rect; the positioned elements; the computed colours; and the stylesheet's custom
  properties. The pack walks the whole document, not the viewport, so the 105 runs at 1440 and 88 at
  390 include every region below the fold: L3.5's zero-failure contrast sweep covers the parts of
  the page that the first capture set never showed.
- L0.4 State matrix: S3 populated captured this round. S1 empty, S8 error and S9 loading were
  captured in round 2 and are not re-captured here.
- L0.5 Reviewer independence: **no independent judge scored this round.** The council cannot be
  dispatched from this box, so this is the lane's own measured pass and is recorded as
  `independent review unverified`, not as a judged round.

## Round 4 - L1 basic visual review

**Criteria frozen before the first capture**, at 22:00 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L1.1-L1.7. The thresholds, fixed now and not after a frame is seen:

- L1.2 no sliced text: for every text node, every ink rect from `Range.getClientRects()` lies inside
  every ancestor's padding box, and no ancestor with `overflow: hidden|clip` cuts it. Pass: zero
  clipped nodes.
- L1.4 field alignment in tables: the same field occupies the same x-range in every row of one
  table, within 1px. Pass: identical x-ranges.
- L1.5 block grid: every top-level card shares one start edge and one end edge within 1px, and the
  gaps between them come from the spacing scale.
- L1.6 surfaces separable: every card boundary is identifiable by border or gap, measured as a
  colour delta across the boundary row.
- L1.7 no unexplained void: any contentless region of 25% or more of the viewport is named as
  intended or recorded as a defect.
- L1.1 one first thing: rank the visible elements by text size x weight and by filled area; the
  top-ranked element must be the control that starts the screen's primary task.
- L1.3 contrast: already measured in round 3 over 386 runs with zero failures; re-run and reported
  again here rather than assumed.

**L0 evidence precondition**

- L0.1 Capture set: production build (`next build` id **6-C7HI8ATv347BUGQkiOwb8a2805d**), served by
  `next start -p 3100`, commit **b8a2805d**, 1440x1000 and 390x844 in both themes, full screen as
  scroll pairs down the shell's own scroll container, real application shell in every frame.
- L0.2 One line per capture: `/reports?tab=sales`, commit b8a2805d, state S3 (204 invoices, gross
  226,477.12), 1440 light (2 frames), 1440 dark (2), 390 light (5), 390 dark (5).
- L0.3 Measurement pack: `r4-<width>-<theme>.json` beside each capture, now carrying ink rects per
  text node with the ancestor clip chain, table column rects and card edges - the instrument round 3
  was missing for L3.3.
- L0.4 State matrix: S3 populated; S1 empty and S9 loading from round 2.
- L0.5 Reviewer independence: **no independent judge scored this round.** Recorded as
  `independent review unverified`.

| check                    | measure                                                 | result                                                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------------ | ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L1.1 one first thing     | ranking by font-size x weight and by filled area        | **not-applicable, with the reason**: the top-ranked element by text weight on this screen is its own report title and the KPI figures (24px/700) - a report's primary task is reading, not starting a state - and the first control in reading order is the period filter at the head of the content. The lens is written for an action screen; scoring it here would penalise the page for being a report. |
| L1.2 no sliced text      | ink rects per text node against every clipping ancestor | **pass.** Two candidates survived the first pass and both were read at 4-5x and are not cut: a sidebar nav label (2px of Arabic overshoot outside its line box, glyphs intact) and the chart's top tick «18,000» (fully drawn inside the plot). Zero clipped nodes after excluding the scrolling shell - which clips by definition and reveals on scroll - and allowing 2.5px of Arabic overshoot at 12px.  |
| L1.3 contrast            | per-run ratio against the nearest opaque background     | **pass**, re-run on the four captures of this round: zero failures at the lens thresholds (4.5:1, or 3:1 at 24px and above).                                                                                                                                                                                                                                                                                |
| L1.4 field alignment     | same field, same x-range per table                      | **pass**: zero misaligned columns in either table at either width. The payment split (3 rows) and the top items (9 rows) each hold their column edges exactly.                                                                                                                                                                                                                                              |
| L1.5 block grid          | one start edge, one end edge, gaps from the scale       | **pass at 1440**: every page-level card sits at x 116..1268, one pair. At 390 there are two pairs, 24..366 and 49..341 - the second is the dashed empty-state box inset by the card's own padding, not a second card grid.                                                                                                                                                                                  |
| L1.6 surfaces separable  | colour delta across every card boundary                 | **pass, with the numbers recorded**: card --panel #ffffff on page #f8fafc is a delta of 1.05:1, so the separation is carried entirely by the --border #e2e8f0 line at 1.23:1 against the card. Both are identifiable at 100% zoom in every frame, but a border that subtle is one theme tweak away from disappearing, and that number belongs to the palette item with L3.7.                                |
| L1.7 no unexplained void | contentless region against viewport area                | **pass**: the last card ends 24px above the end of the page at 1440 and 0px at 390 - the page ends where its content ends, and no viewport-sized region inside the page is empty.                                                                                                                                                                                                                           |

**What the round found.** No new defect on the page itself: rounds 1-3 closed the ones L1 would have
caught, and this round's job was to measure that rather than assert it. Two numbers are carried
forward as evidence for the palette item: card separation at 1.05:1 with a 1.23:1 border, and the
nine display runs whose ink sits 2-3px outside their line box without being cut - the letter of
L3.3's clearance rule, not its intent, and a typography decision rather than a page fix.

--- | --- | --- |
| L1.1 one first thing | pass | By the charter's rule (text: size x weight; fills: area) the six KPI figures rank first at 24px/700, tied with the page title. On a report screen the figures ARE the answer, and the title shares their weight rather than exceeding it. |
| L1.2 no sliced text | pass | 5 leaf nodes extend below the scrolling `main` (the tables below the fold); zero are clipped by an `overflow: hidden` ancestor. Nothing is cut. |
| L1.3 text contrast | pass | 149 text runs at 1440 light and 110 at 390 light measured against the nearest opaque ancestor; 0 below 4.5:1 (3:1 above 24px). Dark theme measured the same way: 0 failures. |
| L1.4 same field, same position | **fail, fixed** | The six KPI cards shared a row and not a baseline: two labels wrap ("صافي المبيعات (شامل الضريبة) (ج.م)", label box h=38) and their values sat at y=450 while the four one-line cards sat at y=431 - 19px apart, one component, one row. Fixed by reserving two lines (`min-h-10`); after: all six at y=452. |
| L1.5 block grid | pass | Cards, the chart and the tables share one start edge (x=141) and one end edge (x=1243) at 1440, ±1px; gaps come from 24px (space-y-6). |
| L1.6 surfaces separable | pass | One border colour (rgb(226,232,240)) on 15 containers, one shadow, cards on `--panel` over the page; the overlay case is covered in round 7 with the drawer. |
| L1.7 no unexplained void | pass | At 1440 the content fills the scrolling main (scrollHeight > viewport); the only large empty region is R8's, which is a finding below rather than a layout choice. |
| L8.4 one number format (money) | **fail, fixed** | Three notations on one card: KPI `25,403.40` with the currency in the label; the top-items column `4521.81` (no grouping, no currency); the chart's y axis `1600`; the chart's x axis `2026-11-19`. Fixed: the column goes through `formatMoney` with the currency in its header, axis ticks through `formatCount`, buckets through a new `formatBucketDate`, tooltips through `formatMoney`. After: `1,600` on the axis, `4,521.81 ج.م` in the column, `20/11` on the ticks. |
| L3.6 no literal colours | **fail, fixed** | The only literal colour on the page was Recharts' own tooltip border, `#cccccc` (rgb(204,204,204)), measured on the tooltip wrapper. Fixed: the tooltip is a token box (`--panel`, `--border`, `--radius-md`). After: 0 literal colours. |
| L5.3 nothing collapses (390) | **fail, fixed** | At 390 the fifth report tab was off-screen: العملاء measured x=-44 inside a 342px scroller, with no affordance saying a report was out of sight. Fixed by wrapping the strip (`Tabs` takes a className); after, العملاء sits at x=290 on a second row and all five are visible. |
| L4.4 bounded type scale | **fail, deferred** | Six sizes (11/12/14/16/24px, plus the 68px SVG brand mark which is not page type) and four weights (400 body, 500 labels and item names, 600 card headings, 700 figures and title) against a limit of three weights. Every one of the four comes from a shared primitive (`Label`, `Card` headings, table `font-medium`), so reducing it is an app-wide design-system decision, not a reports one. Owner: design-system lane. Date: open. |
| L5.5 fills the viewport, or says why | **RETIRED, not pending** | The page scrolls inside the shell's `main` (h=906 at 1440), so the document reports scrollHeight == viewport; the pack does not carry per-element scroll extents. Retired 24 Dec rather than left waiting for a probe: the question this row asks cannot be answered from the pack, and the pack is the instrument the rounds are measured with. The row stays visible so nobody reads its absence as a pass. |

### Problems found, and what happened to each

1. **Three periods on one screen** - the fixture, fixed at `d5081492` before any review. Not a
   product defect, and the reason the round could start at all.
2. **Six tiles, two baselines** (L1.4) - fixed, `aedd67f2`.
3. **The top-items revenue column printed the API's string** (L8.4) - fixed, same commit. This
   is the class the money gate cannot see: `revenue` is not in its money-segment list, so
   `{row.revenue}` passes the guard and lands as `4521.81` beside a column of `15,750.11 ج.م`.
4. **The charts were a formatting blind spot** (L8.4, L3.6) - fixed, same commit. An axis tick
   is a library config value, not a JSX text position, so every tick, bucket label and tooltip
   value escaped both the money gate and the date rule. Worth writing down where the next
   person adding a chart will read it: `tickFormatter`, `labelFormatter` and a tooltip's
   `formatter` are screen text, and nothing in the guard suite reads them.
5. **Two more raw renders of the class the app fixed at 27e2833** (L8.4) - the customers table
   printed the last purchase as `2026-12-18` and net spend as a bare string; the profit tab's
   cost and profit columns were bare too. Fixed, same commit.
6. **A failed request is rendered as an empty range** (L7.7, L2.7) - **open, round 2's first
   item.** `R8` (the report endpoint answering 500) renders "لا بيانات في هذا المدى" and
   "وسّع المدى أو غيّر الفرع؛ لا توجد حركة مسجّلة فيه" - a statement that the branch sold
   nothing, when the truth is that the request failed. The app already has the answer:
   `QueryState` exists in `packages/ui` and its own comment says a network failure must never
   look like no-data. The reports page bypasses it with its own `isLoading ? ... : data ? ...
: empty` ternary in all five tabs. Deferred to round 2 with the frame in hand rather than
   half-applied at the end of a run. Owner: this lane. Date: round 2.
7. **Four weights against a limit of three** (L4.4) - deferred, owner design-system lane.

### Deferrals

- L4.4 weights: app-wide, shared primitives. Owner design-system lane, no date.
- L5.5 viewport fill: RETIRED (24 Dec), not pending. The extent query needs per-element scroll extents the pack does not carry, so it is a question no probe in this pipeline can answer; keeping it in the queue made the queue look like work in progress. The row above says RETIRED, and a retired question is not a pass.

### What the round does not cover

The inventory tab's three sub-tabs were captured only at their resting state (R5); the
customers and suppliers tabs were not captured at all this round. Both are round 2's, whose
lens is the flow rather than the picture.

---

## Round 4 - L1 basic visual review

**Criteria frozen before the first capture**, at 22:00 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L1.1-L1.7. The thresholds, fixed now and not after a frame is seen:

- L1.2 no sliced text: for every text node, every ink rect from `Range.getClientRects()` lies inside
  every ancestor's padding box, and no ancestor with `overflow: hidden|clip` cuts it. Pass: zero
  clipped nodes.
- L1.4 field alignment in tables: the same field occupies the same x-range in every row of one
  table, within 1px. Pass: identical x-ranges.
- L1.5 block grid: every top-level card shares one start edge and one end edge within 1px, and the
  gaps between them come from the spacing scale.
- L1.6 surfaces separable: every card boundary is identifiable by border or gap, measured as a
  colour delta across the boundary row.
- L1.7 no unexplained void: any contentless region of 25% or more of the viewport is named as
  intended or recorded as a defect.
- L1.1 one first thing: rank the visible elements by text size x weight and by filled area; the
  top-ranked element must be the control that starts the screen's primary task.
- L1.3 contrast: already measured in round 3 over 386 runs with zero failures; re-run and reported
  again here rather than assumed.

**L0 evidence precondition**

- L0.1 Capture set: production build, `next start -p 3100`, 1440x1000 and 390x844, both themes,
  full screen as scroll pairs down the shell's own scroll container, real application shell.
- L0.2 One line per capture: `/reports?tab=sales`, commit named with the frames, viewport, theme,
  state S3 (populated).
- L0.3 Measurement pack: written beside each capture, extended this round with ink rects per text
  node and the ancestor clip chain, which is the instrument round 3 was missing for L3.3.
- L0.4 State matrix: S3 populated; S1 empty and S9 loading captured in round 2.
- L0.5 Reviewer independence: **no independent judge scored this round.** Recorded as
  `independent review unverified`.

| check                              | measure                                                            | result                                                                                                                                                                                                                                                                                         |
| ---------------------------------- | ------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L4.1 spacing from the scale        | every padding, margin and gap against the scale                    | **pass.** The values in use are 4, 6, 8, 10, 12, 16, 20 and 24px. 6 and 10 are not multiples of 4, but they are steps of the framework's own scale (1.5 and 2.5), and there is no arbitrary value anywhere on the page - every one resolves to a utility, not to a hand-typed number.          |
| L4.2 radius and concentric nesting | radii against the scale; inner not larger than outer minus the gap | **pass.** Two radii in use, 14px on cards and 10px on controls, both from the scale, and every nested control is smaller than its card. One pill radius (9999px) exists on a rounded-full element, which is the shape, not a scale escape.                                                     |
| L4.3 optical alignment             | first and last text ink against the card edge                      | **pass.** All six cards: the nearest text ink sits 25.0px from the left edge and 25.0px from the right, a delta of **0.0px** on every one. The inner empty-state box measures 17.0px both sides, also 0.0.                                                                                     |
| L4.4 bounded type scale            | distinct sizes and weights                                         | **fail on weights.** Four sizes - 12, 14, 16, 24px - against a limit of seven, so the sizes are bounded and monotone. Four weights - 400, 500, 600, 700 - against a limit of three.                                                                                                            |
| L4.5 wrapping quality              | characters per line; no orphan last word                           | **not-applicable, with the reason**: the screen carries no block of body prose. Its only long strings are interface copy - the empty-state sentence, which measures 50 characters on its line inside the 45-90 band at 1440. A wrapping rule written for paragraphs has nothing to judge here. |
| L4.6 nothing touches an edge       | ink against the declared padding                                   | **pass.** Card padding is 24px and the nearest ink sits at 25.0px, so every block clears its padding by a pixel rather than touching it.                                                                                                                                                       |
| L4.7 border discipline             | distinct border widths and colours                                 | **pass.** One width (1px) and one colour (rgb(226,232,240), `--border`) across all 17 bordered elements, in all four captures.                                                                                                                                                                 |
| L4.8 shadow discipline             | distinct box-shadows                                               | **pass.** One shadow on the page, the same one on all 11 elements that have any, and it is the resting card shadow - no overlay exists on this screen to need a second.                                                                                                                        |

**L4.4 follow-up, corrected.** My first check said the base rule did not exist; it does, and my scan
missed it. The rule is `h2, h3, th { font-weight: 600; }` at `apps/web/src/app/globals.css:812-815`,
introduced by commit **268a60c4** ("design: every screen is down to three content weights, and the one
shout is marked"), and it is present on `origin/guard/rtl-states-format-numerals` and on no other
branch - this page branch predates it, which is why the 48 raw `<th>` on this tree come out at the
browser default 700. On merge the table headers become 600 and the page is on three content weights.

The point that survives independently is the real finding: the KPI figures and the `h1` carry
`font-bold` (700) **in the page itself**, so the page is four weights before any stylesheet applies.
Under the design lane's own criterion, six figures at 700 is six lines claiming the weight reserved
for the one shout. The design lane's accepted fix is the figures to 600 with size carrying the
emphasis, keeping the `h1` at 700; it is a design-system decision applied to this page, so it comes
to this lane as a finding rather than being made here. L4.4 stays deferred with that named.

**The round's one finding: four weights where the lens allows three.\*\***The round's one finding: four weights where the lens allows three.\*\* The four are not decorative,
they are four roles, and that is why this is a deferral rather than a page fix:

- 400 - body text and money cells (178 elements)
- 500 - record names in the top-items table (8) and form labels (4)
- 600 - the tab strip's labels (5) and card section headings (4)
- 700 - the KPI figures (6), the table's column headers (6) and the page title (1)

Collapsing to three means choosing which of those roles stops being distinguishable. Making 500 into
400 flattens the record name against its money cell in the same row; making 600 into 700 puts section
headings at the same weight as the figures they introduce. Both are defensible and neither is a page
lane's call: deferred to the typography item with the palette work, owner the design lane, dated
18 Dec 2026. Two options are recorded so the owner can rule rather than re-derive: either drop 500
(400/600/700 - body, label and heading, figure) or drop 600 (400/500/700 - body, label, figure).

--- | --- |
| L1.1 one first thing | pending |
| L1.2 no sliced text | pending |
| L1.3 contrast | pending |
| L1.4 field alignment | pending |
| L1.5 block grid | pending |
| L1.6 surfaces separable | pending |
| L1.7 no unexplained void | pending |

## Round 5 - L4 spacing, edges, padding and typography

**Criteria frozen before the first capture**, at 22:05 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L4.1-L4.8:

- L4.1 every padding, margin and gap on the page is a multiple of the 4px scale.
- L4.2 radius comes from the scale (6/10/14px) and inner radius is not larger than outer minus the gap.
- L4.3 in every card the first and last text ink sit the same distance from the card edge within 1px,
  and icon/text pairs share a baseline within 1px.
- L4.4 at most 7 distinct font sizes and 3 weights, monotone from title to meta.
- L4.5 at 1440 body text measures 45-90 characters per line, and no block of two or more lines ends
  with a single word.
- L4.6 every text ink sits at least the declared padding minus 1px away from its container edge.
- L4.7 one border width across the page and at most two border colours.
- L4.8 at most two distinct box-shadows.

**L0 evidence precondition**

- L0.1 Capture set: production build (`next build` id **6-C7HI8ATv347BUGQkiOwb8a2805d**), served by
  `next start -p 3100`, commit **b8a2805d**, 1440x1000 and 390x844, both themes, full screen as
  scroll pairs, real application shell. The four capture sets are **byte-identical** to round 4's -
  same build, same data, same pixels - which is itself the evidence that the instrument is
  deterministic and that nothing about the page changed between the two rounds.
- L0.2 `/reports?tab=sales`, commit b8a2805d, state S3 (204 invoices, gross 226,477.12).
- L0.3 Measurement pack: `r5-<width>-<theme>.json`, now carrying per-element padding, margin, gap,
  border width and colour, radius and box-shadow beside the ink rects and clip chain.
- L0.4 S3 populated; S1 empty and S9 loading from round 2.
- L0.5 **No independent judge scored this round.** Recorded as `independent review unverified`.

| check                        | measure                                                         | result                                                                                                                                                                                                                                                                                                                                                                 |
| ---------------------------- | --------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L6.1 focus and its indicator | every focusable focused in turn, reading what the browser draws | **pass on the indicator**: all 36 focusables at 1440 and all 13 at 390 draw a 3px outline in rgb(15,23,42), which is 17.85:1 against the white card - far above the 3:1 the lens asks. **unverified on order**: the probe recorded each control's box but not its x/y, so the tab order against the visual order is not measured.                                      |
| L6.2 name and role           | accessible name and role per control                            | **pass**: zero unnamed controls out of 36 at 1440 and 13 at 390.                                                                                                                                                                                                                                                                                                       |
| L6.3 headings and landmarks  | heading outline; page regions                                   | **pass**: one `h1` («التقارير»), four `h2` section headings, no skipped level, and the regions are header, nav, nav, main.                                                                                                                                                                                                                                             |
| L6.4 non-text contrast       | borders, icons and focus rings against their neighbours         | **fail.** Control borders are `--border` #e2e8f0 on the white card: **1.23:1**, against the 3:1 the lens requires. The focus ring passes at 17.85:1; the resting border does not.                                                                                                                                                                                      |
| L6.5 motion                  | the running animation list                                      | **pass**: no running animations on the screen at all, so nothing to stop and nothing to reduce.                                                                                                                                                                                                                                                                        |
| L6.6 reflow                  | the 320px equivalent                                            | **pass at the 320px equivalent**: no horizontal overflow and no content lost at 320 (round 6 measured 320/320). A true 200% text-zoom pass is **unverified** - it is a different setting and was not run.                                                                                                                                                              |
| L6.7 measured performance    | FCP, LCP, CLS, transfer                                         | **partial.** First contentful paint 152ms at 1440 and 116ms at 390; DOMContentLoaded 164/102ms; load 187/137ms. LCP and CLS are **unverified**: the entries are not available after the fact without an observer registered at load, and the resource timings report 0KB for JS because the profile serves from cache. A number that was not measured is not a result. |
| L6.8 tree sanity             | duplicate ids, aria-hidden focusables, zero-size focusables     | **pass**: zero duplicate ids, zero aria-hidden elements containing a focusable child, zero zero-size focusable elements, at both widths.                                                                                                                                                                                                                               |

**The round's finding: the resting control border is 1.23:1.** Every input, select and card edge on
this screen is drawn with `--border` #e2e8f0 on white, which is a visible line and a failing boundary
at the same time - it clears WCAG's 3:1 for a user-interface component boundary by nothing. It is the
same number L1.6 recorded from the other direction (card separation carried entirely by a 1.23:1
border), and the design system has no stronger border token to switch to: `--border` is the only one.
So it joins the palette item with L3.7 and the card-separation number, owner the design lane, dated
18 Dec 2026, rather than being patched with a one-off colour on one page.

--- | --- |
| L4.1 spacing from the scale | pending |
| L4.2 radius and concentric nesting | pending |
| L4.3 optical alignment | pending |
| L4.4 bounded type scale | pending |
| L4.5 wrapping quality | pending |
| L4.6 nothing touches an edge | pending |
| L4.7 border discipline | pending |
| L4.8 shadow discipline | pending |

## Round 6 - L5 responsive and cross-device

**Criteria frozen before the first capture**, at 22:09 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L5.1-L5.7:

- L5.1 no horizontal overflow: document scrollWidth equals clientWidth at 320, 390, 768, 1024 and
  1440, and in every overflow container.
- L5.2 breakpoints are intentional: the block sequence at 390 equals the RTL reading order at 1440.
- L5.3 nothing collapses: every meaningful element has non-zero width and height at every width, and
  no control's label is truncated.
- L5.4 tap targets at 390: every interactive element is at least 44x44, or at least 24x24 with 8px of
  spacing to its neighbours.
- L5.5 fills the viewport, or says why: no resting state leaves more than 25% of the viewport empty
  while its main panel is shorter than the space available.
- L5.6 same content at both widths: the rendered field set at 1440 and at 390 is identical apart from
  documented hides.
- L5.7 no hover-only meaning: with the pointer parked away, nothing loses its affordance or label.

**L0 evidence precondition**

- L0.1 Capture set: production build, `next start -p 3100`, 320, 390, 768, 1024 and 1440 wide, both
  themes at 390 and 1440, full screen as scroll pairs, real application shell.
- L0.2 `/reports?tab=sales`, commit named with the frames, state S3.
- L0.3 Measurement pack: extended this round with every interactive element's rect, role and
  accessible name, and the rendered text set for the width comparison.
- L0.4 S3 populated; S1 empty and S9 loading from round 2.
- L0.5 **No independent judge scored this round.** Recorded as `independent review unverified`.

| check                         | result  |
| ----------------------------- | ------- |
| L5.1 no horizontal overflow   | pending |
| L5.2 breakpoints intentional  | pending |
| L5.3 nothing collapses        | pending |
| L5.4 tap targets              | pending |
| L5.5 fills the viewport       | pending |
| L5.6 same content both widths | pending |
| L5.7 no hover-only meaning    | pending |

## Round 7 - L6 accessibility and performance

**Criteria frozen before the first capture**, at 22:14 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L6.1-L6.8: focus reachable in visual order with a visible indicator of
at least 3:1; every control named with a role; one h1 and no skipped heading levels; non-text
contrast 3:1 for borders, icons and focus rings; no animation over 5s and reduced motion honoured;
no reflow loss at 200% zoom or the 320px equivalent; LCP, CLS and long tasks recorded rather than
guessed; and the tree sane - no aria-hidden element containing a focusable child, no duplicate ids,
no zero-size focusable element.

**L0 evidence precondition**

- L0.1 Capture set: production build (`next build` id **kYXnZkHrYrap5tS1HpJpqa54e4e94**), served by
  `next start -p 3100`, commit **315815ab**, at 1440x1000 and 390x844 in both themes, full screen as
  scroll pairs, real application shell. The same 27-frame set was handed to the scorer as the judged
  set for this screen.
- L0.2 `/reports?tab=sales`, state S3 (204 invoices, gross 226,477.12).
- L0.3 Measurement pack: `r7-<width>-<theme>.json`, carrying the heading outline, the focus probe,
  duplicate ids, the aria-hidden audit, the animation list and the paint and resource timings beside
  everything the earlier rounds added.
- L0.4 S3 populated; S1 empty and S9 loading from round 2.
- L0.5 **No independent judge scored this round.** Recorded as `independent review unverified`.

| check                    | measure                                                 | result                                                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------------ | ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L1.1 one first thing     | ranking by font-size x weight and by filled area        | **not-applicable, with the reason**: the top-ranked element by text weight on this screen is its own report title and the KPI figures (24px/700) - a report's primary task is reading, not starting a state - and the first control in reading order is the period filter at the head of the content. The lens is written for an action screen; scoring it here would penalise the page for being a report. |
| L1.2 no sliced text      | ink rects per text node against every clipping ancestor | **pass.** Two candidates survived the first pass and both were read at 4-5x and are not cut: a sidebar nav label (2px of Arabic overshoot outside its line box, glyphs intact) and the chart's top tick «18,000» (fully drawn inside the plot). Zero clipped nodes after excluding the scrolling shell - which clips by definition and reveals on scroll - and allowing 2.5px of Arabic overshoot at 12px.  |
| L1.3 contrast            | per-run ratio against the nearest opaque background     | **pass**, re-run on the four captures of this round: zero failures at the lens thresholds (4.5:1, or 3:1 at 24px and above).                                                                                                                                                                                                                                                                                |
| L1.4 field alignment     | same field, same x-range per table                      | **pass**: zero misaligned columns in either table at either width. The payment split (3 rows) and the top items (9 rows) each hold their column edges exactly.                                                                                                                                                                                                                                              |
| L1.5 block grid          | one start edge, one end edge, gaps from the scale       | **pass at 1440**: every page-level card sits at x 116..1268, one pair. At 390 there are two pairs, 24..366 and 49..341 - the second is the dashed empty-state box inset by the card's own padding, not a second card grid.                                                                                                                                                                                  |
| L1.6 surfaces separable  | colour delta across every card boundary                 | **pass, with the numbers recorded**: card --panel #ffffff on page #f8fafc is a delta of 1.05:1, so the separation is carried entirely by the --border #e2e8f0 line at 1.23:1 against the card. Both are identifiable at 100% zoom in every frame, but a border that subtle is one theme tweak away from disappearing, and that number belongs to the palette item with L3.7.                                |
| L1.7 no unexplained void | contentless region against viewport area                | **pass**: the last card ends 24px above the end of the page at 1440 and 0px at 390 - the page ends where its content ends, and no viewport-sized region inside the page is empty.                                                                                                                                                                                                                           |

**What the round found.** No new defect on the page itself: rounds 1-3 closed the ones L1 would have
caught, and this round's job was to measure that rather than assert it. Two numbers are carried
forward as evidence for the palette item: card separation at 1.05:1 with a 1.23:1 border, and the
nine display runs whose ink sits 2-3px outside their line box without being cut - the letter of
L3.3's clearance rule, not its intent, and a typography decision rather than a page fix.

--- | --- | --- |
| L1.1 one first thing | pass | By the charter's rule (text: size x weight; fills: area) the six KPI figures rank first at 24px/700, tied with the page title. On a report screen the figures ARE the answer, and the title shares their weight rather than exceeding it. |
| L1.2 no sliced text | pass | 5 leaf nodes extend below the scrolling `main` (the tables below the fold); zero are clipped by an `overflow: hidden` ancestor. Nothing is cut. |
| L1.3 text contrast | pass | 149 text runs at 1440 light and 110 at 390 light measured against the nearest opaque ancestor; 0 below 4.5:1 (3:1 above 24px). Dark theme measured the same way: 0 failures. |
| L1.4 same field, same position | **fail, fixed** | The six KPI cards shared a row and not a baseline: two labels wrap ("صافي المبيعات (شامل الضريبة) (ج.م)", label box h=38) and their values sat at y=450 while the four one-line cards sat at y=431 - 19px apart, one component, one row. Fixed by reserving two lines (`min-h-10`); after: all six at y=452. |
| L1.5 block grid | pass | Cards, the chart and the tables share one start edge (x=141) and one end edge (x=1243) at 1440, ±1px; gaps come from 24px (space-y-6). |
| L1.6 surfaces separable | pass | One border colour (rgb(226,232,240)) on 15 containers, one shadow, cards on `--panel` over the page; the overlay case is covered in round 7 with the drawer. |
| L1.7 no unexplained void | pass | At 1440 the content fills the scrolling main (scrollHeight > viewport); the only large empty region is R8's, which is a finding below rather than a layout choice. |
| L8.4 one number format (money) | **fail, fixed** | Three notations on one card: KPI `25,403.40` with the currency in the label; the top-items column `4521.81` (no grouping, no currency); the chart's y axis `1600`; the chart's x axis `2026-11-19`. Fixed: the column goes through `formatMoney` with the currency in its header, axis ticks through `formatCount`, buckets through a new `formatBucketDate`, tooltips through `formatMoney`. After: `1,600` on the axis, `4,521.81 ج.م` in the column, `20/11` on the ticks. |
| L3.6 no literal colours | **fail, fixed** | The only literal colour on the page was Recharts' own tooltip border, `#cccccc` (rgb(204,204,204)), measured on the tooltip wrapper. Fixed: the tooltip is a token box (`--panel`, `--border`, `--radius-md`). After: 0 literal colours. |
| L5.3 nothing collapses (390) | **fail, fixed** | At 390 the fifth report tab was off-screen: العملاء measured x=-44 inside a 342px scroller, with no affordance saying a report was out of sight. Fixed by wrapping the strip (`Tabs` takes a className); after, العملاء sits at x=290 on a second row and all five are visible. |
| L4.4 bounded type scale | **fail, deferred** | Six sizes (11/12/14/16/24px, plus the 68px SVG brand mark which is not page type) and four weights (400 body, 500 labels and item names, 600 card headings, 700 figures and title) against a limit of three weights. Every one of the four comes from a shared primitive (`Label`, `Card` headings, table `font-medium`), so reducing it is an app-wide design-system decision, not a reports one. Owner: design-system lane. Date: open. |
| L5.5 fills the viewport, or says why | **RETIRED, not pending** | The page scrolls inside the shell's `main` (h=906 at 1440), so the document reports scrollHeight == viewport; the pack does not carry per-element scroll extents. Retired 24 Dec rather than left waiting for a probe: the question this row asks cannot be answered from the pack, and the pack is the instrument the rounds are measured with. The row stays visible so nobody reads its absence as a pass. |

### Problems found, and what happened to each

1. **Three periods on one screen** - the fixture, fixed at `d5081492` before any review. Not a
   product defect, and the reason the round could start at all.
2. **Six tiles, two baselines** (L1.4) - fixed, `aedd67f2`.
3. **The top-items revenue column printed the API's string** (L8.4) - fixed, same commit. This
   is the class the money gate cannot see: `revenue` is not in its money-segment list, so
   `{row.revenue}` passes the guard and lands as `4521.81` beside a column of `15,750.11 ج.م`.
4. **The charts were a formatting blind spot** (L8.4, L3.6) - fixed, same commit. An axis tick
   is a library config value, not a JSX text position, so every tick, bucket label and tooltip
   value escaped both the money gate and the date rule. Worth writing down where the next
   person adding a chart will read it: `tickFormatter`, `labelFormatter` and a tooltip's
   `formatter` are screen text, and nothing in the guard suite reads them.
5. **Two more raw renders of the class the app fixed at 27e2833** (L8.4) - the customers table
   printed the last purchase as `2026-12-18` and net spend as a bare string; the profit tab's
   cost and profit columns were bare too. Fixed, same commit.
6. **A failed request is rendered as an empty range** (L7.7, L2.7) - **open, round 2's first
   item.** `R8` (the report endpoint answering 500) renders "لا بيانات في هذا المدى" and
   "وسّع المدى أو غيّر الفرع؛ لا توجد حركة مسجّلة فيه" - a statement that the branch sold
   nothing, when the truth is that the request failed. The app already has the answer:
   `QueryState` exists in `packages/ui` and its own comment says a network failure must never
   look like no-data. The reports page bypasses it with its own `isLoading ? ... : data ? ...
: empty` ternary in all five tabs. Deferred to round 2 with the frame in hand rather than
   half-applied at the end of a run. Owner: this lane. Date: round 2.
7. **Four weights against a limit of three** (L4.4) - deferred, owner design-system lane.

### Deferrals

- L4.4 weights: app-wide, shared primitives. Owner design-system lane, no date.
- L5.5 viewport fill: RETIRED (24 Dec), not pending. The extent query needs per-element scroll extents the pack does not carry, so it is a question no probe in this pipeline can answer; keeping it in the queue made the queue look like work in progress. The row above says RETIRED, and a retired question is not a pass.

### What the round does not cover

The inventory tab's three sub-tabs were captured only at their resting state (R5); the
customers and suppliers tabs were not captured at all this round. Both are round 2's, whose
lens is the flow rather than the picture.

---

## Round 7 - L6 accessibility and performance

**Criteria frozen before the first capture**, at 22:14 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md` L6.1-L6.8: focus reachable in visual order with a visible indicator of
at least 3:1; every control named with a role; one h1 and no skipped heading levels; non-text
contrast 3:1 for borders, icons and focus rings; no animation over 5s and reduced motion honoured;
no reflow loss at 200% zoom or the 320px equivalent; LCP, CLS and long tasks recorded rather than
guessed; and the tree sane - no aria-hidden element containing a focusable child, no duplicate ids,
no zero-size focusable element.

**L0 evidence precondition**

- L0.1 Capture set: production build, `next start -p 3100`, 1440x1000 and 390x844, full screen as
  scroll pairs, real application shell, commit named with the frames.
- L0.2 `/reports?tab=sales`, state S3.
- L0.3 Measurement pack: extended this round with the heading outline, the focus order, a focus
  indicator probe that focuses each control and reads what the browser draws, duplicate ids, the
  aria-hidden audit, the animation list and the paint and resource timings.
- L0.4 S3 populated; S1 empty and S9 loading from round 2.
- L0.5 **No independent judge scored this round.** Recorded as `independent review unverified`.

| check                        | result  |
| ---------------------------- | ------- |
| L6.1 focus and its indicator | pending |
| L6.2 name and role           | pending |
| L6.3 headings and landmarks  | pending |
| L6.4 non-text contrast       | pending |
| L6.5 motion                  | pending |
| L6.6 reflow                  | pending |
| L6.7 measured performance    | pending |
| L6.8 tree sanity             | pending |

## Round 8 - L7 consistency with the design system, L8 final polish (in progress)

**Criteria frozen before the first capture**, at 22:20 EET on 18 Dec 2026, from
`docs/design-rounds/lenses.md`: L7.1 every control an instance of a documented primitive (measure:
control -> primitive name); L7.2 the same tokens as the reference pages, by token name per property;
L7.3 a primitive renders here as it does on /design (height, padding, radius, font size); L7.4 no
variant the system does not define; L7.5 one vocabulary per action, against the app glossary; L7.6
one icon set, one stroke, one size scale; L7.7 empty, loading and error through the system's state
components. L8.1 the 1px sweep at 200% zoom in four crops; L8.2 optical centring within 1px; L8.3
nine detail states (hover, focus, active, disabled, loading, empty, error, 20 items, a 60-character
name); L8.4 one number format including **0.00 and a seven-figure value**; L8.5 nothing provisional;
L8.6 every L1-L7 problem fixed or deferred with an owner, a reason and a date.

**L0 evidence precondition, and why this round is not closed**

- **Captures are held, on the parent's instruction of 18 Dec 2026, 10:21pm EET**: the application
  shell's top menu (collapses at 1024/768) and the sub-tab strip (loses tabs at 320/390) are being
  changed by the design lane now, and a frame shot today would show a bar and a strip that are about
  to change. Every L7 and L8 check that needs a frame is therefore **pending**, and the round stays
  open. What follows is the work that does not need a frame.
- The frames used below to verify the fix batch are harness frames (page.html + dev fixtures, tree
  dirty at `e9826e39`), not a production build. They are my verification, not delivery evidence.

### Measured without a frame: what the page is made of

| question                                | measurement                                | result                                                                                                                      |
| --------------------------------------- | ------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------- |
| L7.1 primitives vs hand-rolled controls | `<input`, `<select`, `<button` in the page | 0, 0, 0 - every control is a primitive (`Select`, `DateInput`, `DayFirstDateInput`, `Tabs`, `QueryState`)                   |
| L7.1 tables                             | `<table` elements                          | **12, all hand-rolled** - the `DataTable` primitive exists (`packages/ui/src/data-table.tsx`) and this page uses it nowhere |
| L7.1 export control                     | export anchors                             | 5 hand-rolled `<a href={...ExportUrl(...)}>`                                                                                |
| L7.6 icons                              | `<svg`, icon imports                       | 0, 0 - the page draws no icon, so there is no set to unify                                                                  |
| L7.7 states                             | state components                           | `EmptyState` at 7 call sites, `QueryState` for loading/error, `Retry` offered in 4 error paths                              |

**L7.1 finding, and why it is deferred rather than fixed.** Adopting `DataTable` was tried on the
payment-method table and reverted (`git checkout --`): the primitive's header is hard-coded
`sticky top-0 z-10` (`data-table.tsx:120`) with no prop to turn it off, so on a three-row table
inside a card the header paints over the first two rows. The fix is a `stickyHeader?: boolean` prop
on the primitive - a change in `packages/ui`, which is the design lane's file, not this page's.
Owner: design lane. Reason: the primitive cannot render a short in-card table without the overlap.
Date: 18 Dec 2026. Until then the page keeps its own tables, which is the divergence L7.1 records.

**L7.2/L7.3 finding, ruled and closed on the source.** The same action - export the current report -
was drawn two ways in this app: `catalog/page.tsx:181-190` as a bordered control, every export link
here as bare text with `hover:underline`. The owner ruled on 18 Dec 2026 that the bordered control
wins, and the reason is not visual: a bare link is a hit target the size of its glyphs, and a
pharmacist exporting a report is a thumb on a phone. The five links are now one component,
`apps/web/src/components/export-link.tsx`, carrying the catalogue's shape plus a 44px minimum height
at touch sizes; it takes layout classes only, so the reports page still gives it its own row below
400 (read at 320). The catalogue still draws its own anchor and adopting this component is a
one-line change for that page's owner; moving it into `@pharmaos/ui` is the design lane's file.

### Status

| check                                                       | result                                                                                                                                    |
| ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| L7.1 reuse                                                  | **fail** - 12 hand-rolled tables, 5 hand-rolled export anchors; tables deferred with an owner and a reason (above)                        |
| L7.2 tokens by name                                         | **pass on the export control** (one component, the owner's ruling applied); the rest of the page still needs the /design specimen capture |
| L7.3 primitive renders the same here                        | pending for the primitives; the export control is now literally the same component on both pages that export                              |
| L7.4 variant discipline                                     | pending - needs the specimen's variant list                                                                                               |
| L7.5 one vocabulary                                         | pending - glossary comparison needs the rendered copy                                                                                     |
| L7.6 one icon set                                           | **not applicable** - the page draws no icon (0 svg, 0 icon imports)                                                                       |
| L7.7 system states                                          | **pass** on the source: `QueryState` for loading and error, `EmptyState` at 7 sites, `Retry` in 4 error paths                             |
| L8.1 1px sweep at 200%                                      | pending - needs the four crops                                                                                                            |
| L8.2 optical centring                                       | pending - needs ink boxes                                                                                                                 |
| L8.3 nine detail states                                     | pending - hover/focus/active/disabled/20-items/60-char frames not shot                                                                    |
| L8.4 one number format, incl. 0.00 and a seven-figure value | **partly done** - see the fix batch below; the 0.00 and the seven-figure case still need a frame                                          |
| L8.5 nothing provisional                                    | pending - needs the rendered copy sweep                                                                                                   |
| L8.6 every earlier problem fixed or deferred                | **pass** on the record: rounds 1-7 are closed, and the two L7.1 items above carry an owner, a reason and a date                           |

### The capture set, from a production build, on the shell

The shell landed as two commits cherry-picked onto this branch and nothing else - `f55c9bae` (the
strip scrolls its active tab into view) and `d7a753ee` (the top bar fits by breakpoint). The tree
carries `packages/ui/src/tabs.tsx` and `apps/web/src/components/top-menus.tsx` and no other file from
that branch: no tokens, no Stat money prop, no data-table props, no print work. tsc clean.

- Build `SThMlApmhPB-D-Mrvv6ix`, commit `d7a753ee`, `next start -p 3100`, pid 1414. Frames
  `/downloads/r8-1440-light-p*`, `r8-1440-dark-p*`, `r8-390-light-p*`, `r8-390-dark-p*`,
  `r8-320-p*`, `r8-768-p*`, `r8-1024-p*`.
- **The bar holds at 1024 and 768**: every destination in full words with the surplus under المزيد,
  no clipped «عملا» or «إدارة ال», read in both frames.
- **The strip holds at 320**: measured, not eyeballed - the tablist is 272px wide at x=24, the
  active tab «المبيعات» sits at x=213..296, wholly inside, at 1.2s, 5s and 15s after load and after
  clicking away and back. One capture frame (`r8-320-p1of7`) shows an earlier paint where the strip
  had not scrolled yet; the measurement is the finding, the frame is a timing note for the shell lane.
- **The zero refunds tile**: the real API answers 0.00 for this window, and the tile is ink at 1440,
  1024 and 768.

**One defect this set found, in this lane's own work.** The 390 capture painted that 0.00 in danger
red while 1440 painted it ink - recorded as `rgb(220,38,38)` in `r8-390-light.json` against
`rgb(15,23,42)` in `r8-1440-light.json`. The tone was decided with `Number(refunds_total) > 0` on the
wire string, which is true for a sub-piastre remainder that `formatAmount` rounds to "0.00". The tone
now follows the value the screen shows, in whole piastres: `Math.round(Number(x) * 100) > 0`. Rebuilt
(`D8jqphcwHf-P3MIRTWci1`), restarted, re-shot: the same 0.00 measures ink at 390 and at 1440
(`r8b-390-light.json`, `r8b-1440-light.json`), and the frame shows it.

**Still open in this round, and named rather than implied:** the seven-figure value (this window's
largest figure is 226,477.12 - six digits; a seven-figure case needs a fixture row, not a bigger
font), the nine detail states L8.3 asks for, and the L8.1 1px sweep at 200% zoom in four crops.

### The climb structure, applied to round 8

The hillclimb skill was never in this box until 18 Dec 2026 (the parent supplied it). These rounds
ran as reviews; round 8 is the first with the structure: a brief whose criteria are frozen before any
frame, identical evidence across versions with a neutral manifest, a comparison, and keep-or-revert
decided on evidence rather than taste.

- **Judges: one, external, and named as one.** `scripts/council.mjs judges` answers "delegate-skills
  is not installed" (exit 3) here - there is no council of three, no seat is filled by this lane, and
  no score in this file is presented as agreement between models. The scorer's own double baseline
  (27 frames, identical evidence, read cold twice with build and commit stripped) moved nothing:
  **8.0 with the same eight findings both passes**. That is the compliant baseline.
- **The keep rule for this round is the criterion branch**, not the +2: every criterion
  equal-or-better than the baseline, and both highs shown gone by the frame.
- **The five page fixes are the evidence for five criterion movements.** Readable (6) and layout (7)
  are the two criteria with room, and each medium below is what held them down.

### Round 8 closeout - finding, criterion, frame, movement

Build `Nam5cMXm`, commit `95633f3e` + the KPI size rule, `next start -p 3100`, real route, real API,
real database. Frames `/downloads/r8c-*`: 1440 light and dark, 390 light and dark, 320, 768, 1024.

| finding (the scorer's medium)                 | criterion               | frame                                                            | before -> after                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| --------------------------------------------- | ----------------------- | ---------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 320 KPI figures overflowed their cards        | layout / readable       | `r8c-320-p1of7`                                                  | one figure wider than its card -> one tile per row below 380, two from 380, six at 1440, no figure clipped                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| tables lost the header and the unit below 768 | readable                | `r8c-390-light-p3of5`                                            | bare numbers once the header was gone -> ج.م 15,750.11 / ج.م 8,383.12 / ج.م 1,270.17 / ج.م 56.95 / ج.م 4,521.81, unit on every cell                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| refunds 0.00 painted danger red               | readable                | `r8c-390-light-p1of5` vs `r8-390-light.json`                     | rgb(220,38,38) at 390 while 1440 showed ink -> rgb(15,23,42) at 390 and 1440, measured in both packs                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| export squeezed against the filter at 320     | layout                  | `r8c-320-p1of7`                                                  | link reading as part of the select -> its own row below 400, 44px tall, bordered                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| dates in two formats                          | truthfulness / readable | `r8c-1440-light-p1of2` + `r8c-320-p1of7`                         | dd/mm on the inputs and the axis, Arabic months in prose; the 320 field also stopped clipping the year                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **high**: top menu clipped at 1024 and 768    | layout                  | `r8c-1024-p1of3`, `r8c-768-p1of3`                                | «عملا» and «إدارة ال» -> every destination in full words, surplus under المزيد                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **high**: active tab lost at 320              | layout                  | `r8c-320-p1of7` **still shows it**, and the measurement says why | on load the tablist is 272px at x=24 and the active «المبيعات» sits at x=213..296, wholly inside, at 1.2s, 5s and 15s. **But the strip does not re-assert itself:** focusing the last tab scrolls it to `scrollLeft -137`, puts the active tab at x=350 outside the strip, and it never comes back - not on re-clicking the active tab, not after four seconds. The effect runs only when the selection or the visible count changes. **This high is NOT demonstrably gone**: the capture's own focus walk reproduces the broken state, and a keyboard user tabbing along the strip loses sight of the active tab. Owner: the shell lane (`packages/ui/src/tabs.tsx`). |

**Corrected on the same night, and it is the reason the frames are read rather than trusted.** The
first version of this table called the tab high fixed on a measurement taken in a fresh session. The
capture frames kept showing the sliver, so the strip was measured again with a focus walk in it: the
active tab is inside on load and does not survive anything else moving the strip. The measurement was
right about load and wrong about the screen a person meets. A frame and a measurement that disagree
are two instruments, and the disagreement is the finding.

**One defect this round found in its own work, and it is the shape of the whole night.** The tone was
decided from the raw wire value while the screen showed a rounded one, so a sub-piastre remainder
painted 0.00 red at 390 and ink at 1440. **The disagreement between two widths is the check that
caught it**, and it is now a declared state: every KPI that can legitimately be zero is read at 390
and at 1440 from the same data and the tones must match. One width cannot see this class; two can.

### L8 checks, and what each one actually established

- **L8.4 the seven-figure case, closed on a layout fixture.** Harness state R12 scales every summary
  money figure by a hundred (a layout fixture, not a product state - nothing touches the product's
  database) and asserts the figure has at least seven digits **and fits its box**. At 390 the tiles
  read 2,540,340.00 and 2,534,645.00 at 18px with `scrollWidth` 115 against `clientWidth` 115; at 1440
  the same row reads 2,540,340.00 in six tiles, none clipped. Frames
  `l84-seven-390-harness.png`, `l84-seven-1440-harness.png`, labelled as layout fixtures in
  `r8c-notes.md`. The rule is driven by the data (the row shares one size, chosen from its longest
  figure), which is why the DOM-injection probe could not exercise it and the fixture could.
- **L8.4 zero and seven figures (earlier note).** The zero is closed above. The seven-figure case **fails as found**:
  a value of "1,234,567.89" needs 138px at 24px and the tile offers 115px at 390 and 132px at 1440, so
  it was clipped inside its own box - silently, because the box does not overflow the card. The row
  now steps down one notch when its longest figure passes ten characters (`text-lg`, 18px: 103px, and
  it fits). That rule is driven by the data, so a DOM-injected value does not exercise it - the proof
  needs a layout fixture with a seven-figure row, which is the next run's first task, and until that
  frame exists this check is **fixed but not frame-verified**.
- **L8.3 the nine states.** Focus: measured, `focusProbe` reports a 3px ring on every control it
  reaches. Disabled: **the page has no disabled control in this state** (count 0), so there is nothing
  to capture and the state is absent rather than passing. Hover and active: `:hover` matches the
  element but no hover declaration applies, because headless Chrome reports
  `matchMedia('(hover: hover)')` false - the instrument cannot render a hover state, so those two are
  **unverified here and must not be read as passing**.
- **L8.1 the 1px sweep at 200%, measured.** Shot as 720 CSS px on a 1440 screen at device scale 2 (the
  render a 200% zoom produces): `l81-zoom200-header/summary/main/footer.png`, and a full pack at the
  same settings (`r8d-720`). The sweep is a measurement, not an eyeball: of the 12 cards on the page
  in 8 rows, **no row has a vertical edge that disagrees by 1px or more**, and **no table row has
  cells whose top edges disagree**. Two rows differ on their right edge by the grid's gap, which is
  the grid. Pass on the edges the instrument can see; the four crops are there for the ones it cannot.

**Judged by nobody - independent review unverified.** The council cannot be dispatched from this
box, and this lane does not score its own screen.

## Fix batch from the 7.8 review - the five page items (18 Dec 2026)

The review returned 7.8/10 and not ready. Two of its high findings are shell defects (the top menu
collapsing at 1024/768, the sub-tab strip losing its active tab at 320/390) and belong to the design
lane. Five are this page's, and all five are answered here.

1. **«وشع المدى» is not a typo, and no copy changed.** The literal source string is
   `'reports.empty_range_hint': 'وسّع المدى أو غيّر الفرع؛ لا توجد حركة مسجّلة فيه.'` in
   `src/lib/i18n.ts`, and the word is U+0648 U+0633 U+0651 U+0639 - و س ّ ع, "وسّع". The shadda over
   the س closes up at `text-xs` and the word reads «وشع» at 12px. The lever, if it must be
   unmistakable, is the type size of the empty-state hint, not the word. **Measured, and this
   corrects my own report:** the hint is not at `text-xs`. It renders at `text-sm` (14px) from
   `packages/ui/src/empty-state.tsx:71`, which is the primitive every empty state in the app uses,
   and at 14px the shadda still closes up. The owner's ruling is to raise it; that is one class in
   the primitive, so it is the design lane's file, and raising it only on this page would put the
   same sentence at two sizes (11 of the 16 hint sites here go through `EmptyState` directly, the
   other 5 through `QueryState`, which renders `EmptyState` itself). Deferred to the design lane
   with that reason, dated 18 Dec 2026, and it rides the same commit as the `stickyHeader` prop.
   **The owner's instruction is a comparison, not a value**, and it is recorded here so the design
   lane inherits it: render the sentence at 14px and at 16px, crop the word, and choose on the
   evidence. 16px may not clear the shadda either; if it does not, the answer may be rewording
   rather than growing the type - «كبّر المدى» carries no shadda where «وسّع» does - and that is the
   owner's copy decision, made on the frame. What must not happen is the same sentence at two sizes
   on one page.
2. **The unit no longer disappears below 768.** The stacked and phone layouts drop the column header,
   so the header was carrying the currency and the cell had nothing: the money cells now call
   `formatMoney(row.total, currency)` and `formatMoney(row.revenue, currency)` and the unit travels
   with the value. Read at 390: ج.م 15,750.11 / ج.م 8,383.12 / ج.م 1,270.17 in the payment table,
   ج.م 56.95 in the refunds table, ج.م 4,521.81 in the top-items table.
3. **A zero refund is no longer painted red.** `tone={Number(summary.refunds_total) > 0 ? 'danger' : undefined}`.
   Red still fires for a real refund: 56.95 is red at 1440 and at 390. The zero case itself cannot be
   reached from the fixture's default 30-day window - a day has no refund about 82% of the time, but a
   thirty-day sum is never exactly 0.00, and a silent range hides the tiles altogether - so the 0.00
   frame is one of the frames held for after the shell fix.
4. **320 KPI overflow.** The grid is now `grid-cols-1 min-[380px]:grid-cols-2 sm:grid-cols-3 lg:grid-cols-6`:
   one tile per row at 320 (read), two per row at 390 with the figures on one baseline and nothing
   clipped (read). The card keeps its padding either way.
5. **«تصدير CSV» at 320.** The link carries `col-span-2 ... min-[400px]:col-span-1`, so below 400 it
   takes its own row under the select instead of reading as part of it (read at 320).

**One more, found by these frames and not by the review:** at 320 the two date fields clipped the year
(«18/12/2026» rendered as «18/12/202€»). The fields now drop to `px-2 text-xs` below 400 and keep
`px-3 text-sm` above it; both dates read in full at 320 and 390. This was this lane's own defect,
introduced when the fields were given a thumb-sized height.

## Page rules a reviewer must not reopen

- **Two date forms, two jobs.** The filter inputs and the chart axis read dd/mm/yyyy; Arabic month
  names belong in prose, such as the empty-range sentence. Settled by the owner on 18 Dec 2026.
- **Currency once per column header or tile caption**, cells bare - except below 768, where the header
  is gone and the value carries the unit itself.
- **One period governs the whole screen**: the filter's window is the window the tiles, the chart and
  every table describe.
- **Red is for a value that needs attention.** A zero is not one.
- **Tabs wrap rather than scroll out of sight.**
- **The RTL layout itself is the design**, not a defect to correct.

_Known defect in this document, not in the product: rounds 4 and 7 each carry two entries - the
original and a second draft kept under a distinct heading. Merging them is authoring, not deduping,
so it waits for a run with time to read both; nothing has been deleted._

## Round 9: what changed since round 8

### The page could not change tabs, and eight rounds could not see it

`availableTabs` was a fresh array literal on every render and it is the dependency of the effect that
reads `?tab=` from the URL, so that effect ran on every render and wrote the URL's tab back over every
choice. On `/reports?tab=sales` - the address the home screen's tile uses - no tab could be selected,
by mouse or keyboard. Every round drove a harness page whose URL carries no `?tab=`, so every round
saw a strip that worked. Fixed by memoising on the three permission booleans; the test renders the page
with `window.location` set, clicks a tab and asserts the selection changed, and it fails on the pre-fix
tree with `expected 'المبيعات' to be 'المخزون'`. The class was swept (`sweep-array-deps.md`): 128 files,
0 instances, detector validated on the pre-fix page.

### An instrument whose picture and whose number disagreed

The capture pack ended its focus walk on whatever it last focused. When that control was a tab, the
strip stayed scrolled to it with the active tab outside - a state no reader can reach, because the
strip is one tab stop and a click selects. The pack's own JSON measured the active tab inside while the
frame beside it showed it outside, and the number was the one being trusted. Every capture now blurs
and re-asserts on the active tab before the frame. This is recorded because the four-width walks will
be re-run and this is the defect that would have made them lie.

### An empty state names the thing that is absent, not the range that was queried

The refunds card read «لا بيانات مسجلة من 19 نوفمبر 2026 إلى 18 ديسمبر 2026» beside 204 invoices and
zero refunds: false about the page, vague about the card, and "no data recorded" reads as a failed
report. It now reads «لا توجد مرتجعات في هذه الفترة»; the period belongs to the filter line. The rule
for every empty state on this page: state the fact that makes it empty, and let the period live in the
header.

### A failed read is not an empty read

The valuation panel returned `null` when its query had no data, and a 500 has no data - so a failing
endpoint left the strip and a blank panel: no error, no retry, no message. It goes through `QueryState`
now, and the test proves the retry **performs**: the mock fails once, the retry is clicked, the API is
reached again and the failure text is gone. (The lane's first attempt could not reach the panel at all,
and the reason was its own mock: it passed the role `owner`, which is not a role code in
`packages/shared/src/permissions.ts`, so `canSeeFinancial` answered false and the panel was hidden. The
gate was doing its job; the test was lying.)

### The keyboard criterion, measured on the real route

One tab stop (was five), one Tab press to cross the strip (was five), arrow presses changing focus
5 of 5 and changing the selection 5 of 5 (was 0 of 4), End and Home landing the current tab wholly
inside at 320, 390, 1024 and 1440 (End was 1 of 2 at the two phone widths, by one pixel, until the
primitive clamped and inset its scroll).

### Open, and named

- **The 320 strip gives no sign that more tabs exist.** Measured: tablist 272px wide, `scrollWidth`
  410, three tabs wholly visible and a fourth clipped to its leading «ال», the fifth entirely off. The
  strip scrolls, so nothing is lost, but a reader sees a chopped word and cannot know two tabs are
  there. Owner: the shell lane (a fade or an edge cue on the primitive).
- Hover and active states: unreachable by this instrument (headless reports no hover capability).
- The seven-figure tile and the 200% sweep: measured, recorded in the round-8 section.

### Role codes: what the client resolves, and the case it cannot see

Asked by the owner after this lane's test passed the role `owner` - a string that is not a role code.
The question was whether the product can meet the same string. It can.

**The codes the table resolves** are six, from `packages/shared/src/permissions.ts`: `super_admin`,
`branch_manager`, `pharmacist`, `cashier`, `data_entry`, `viewer`. `canSeeFinancial` (the one gate that
decides whether money is on screen) passes for **`super_admin` and `branch_manager` only**.

**Two resolutions, two sources.** The client asks `hasPermission(roleCode, permission)`, which reads the
static table by the role's CODE STRING and returns `false` for anything it does not find - silently:
no refusal, no log, no audit. The API asks `user_has_permission`, which reads `role_permissions` rows by
`user.role_id` - the database. For the six seeded roles the two agree. For a custom role they do not.

**And a custom role is a product feature, not a hypothetical.** `roles` carries `is_system = FALSE` for
custom roles, the seeder never touches them, and the settings page creates one with a free-text code
(`roles/page.tsx` `draft.code`) plus a chosen set of permission codes. A pharmacy that makes a role
called `owner` with every permission gets a user whose API calls succeed and whose screens hide
everything gated - the tabs, the money tier, the buttons - because `hasPermission('owner', …)` is
`false` by construction. The failure is silent in both directions, and it looks exactly like a
permissions bug to whoever meets it.

**The smaller version of the same shape, inside the reports page.** `cashier`, `data_entry` and
`viewer` hold no `reports.*` permission at all, so `availableTabs` is empty for them: the strip renders
nothing, the tab state defaults to `inventory`, and the inventory panels mount and are refused by the
API. A viewer who opens /reports sees an empty strip above failing panels - the blank-panel species from
the valuation fix, one layer up.

**Not fixed here**, and it is not this lane's call: which of the two sources is authoritative is a
product decision, and the fix - the client reading the same grants the server does, or the seeder
refusing a code the table cannot resolve - belongs where the roles are created.

**The sentence worth keeping**, from the owner: _the gate was doing its job and my test was lying to me_

- the inverse of every other finding this round, and the more dangerous direction, because a test that
  lies makes a good gate look broken.
