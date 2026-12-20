# POS, design review round 2

Page: point of sale (`apps/web/src/app/(app)/pos/page.tsx`).
Round 2 opened on commit `afb3a2b` and is recorded here against the commits that
carry each fix. Every number below was measured at the commit named beside it, at
1440x1000 and 390x844, light and dark where the item is visual. The probe that
produced it is named, because a number without its instrument is not evidence.

Instruments used in this round:

- **A/B probe** (`/tmp/ab.txt`, run through `harness/render.mjs` with
  `HARNESS_PROBE`): for every focusable control in a cart row, records its rect,
  its rect clipped by every clipping ancestor, the intersection area with the
  totals bar, whether its centre is inside the viewport, and `elementFromPoint`
  at its centre when it intersects. Runs at rest first and only then scrolls.
- **Announce sidecar** (`HARNESS_ANNOUNCE=1`): after the shutter, in the same tab,
  counts mutations inside live regions, records each region's role, text before
  and after, whether it was in the viewport when it mutated, the mutation type,
  and the body-wide count as a labelled diagnostic.
- **Pack** (`HARNESS_PACK`): the per-capture measurement dump written beside each
  picture, now carrying `payButton`, `totalSurfaces` and `liveRegions`.
- **State assertions** (`harness/states.mjs`): each state asserts itself in the
  page before the shutter and the run refuses to write a pack when it does not
  hold.

**A capture proves the screen, not the endpoint.** The harness answers
`/api/v1/pos/search` from `harness/fixtures.ts`, so every frame in this log is
evidence about how the screen renders a response, never that the server produces
it. Anything that depends on what the server returns needs an API test; until
`npm run gate:api` existed there was nowhere for one to run, and the first
execution of that suite found a restore that could not run and a search endpoint
that raised on every row it returned.

---

## 1. The totals bar covered the cart at 390

**Problem.** At 390 the totals bar (683-844) painted over row 2's stepper
(692-752) and its delete (749-793) in every cart state. The cart card was 596px
tall with `clientHeight` 596 and `scrollHeight` 596, so it was not a scroller at
all, and the page's own travel was doing the work while the bar floated over the
rows.

**Solution offered.** Make the cart list the scroller with real travel and take
the bar out of the rows' way at narrow width.

**What was applied** (`4000260`). The cart card's content box is capped at narrow
width (`max-h-96`, a scale value, so no arbitrary-value addition) and owns the
vertical scroll; the totals bar is sticky from `sm` up and in flow below the card
below it; the 144px bottom clearance that only existed for a floating bar drops
to `pb-6` at narrow while `sm` keeps `pb-28`.

**Evidence.** A/B probe, S3 and S5 at 390:

|                                       | before (`a0a868d`)                                       | after (`4000260`)                |
| ------------------------------------- | -------------------------------------------------------- | -------------------------------- |
| cart card travel, S3                  | 0px (client 596 = scroll 596)                            | 358px (client 384, scroll 742)   |
| cart card travel, S5                  | 0px                                                      | 3165px (client 384, scroll 3549) |
| controls intersecting the bar, S3     | 4 of 14, `elementFromPoint` returns `div` at each centre | 0 of 14                          |
| controls reachable and clear, S3 / S5 | 14/14 and 82/82 reachable                                | 14/14 and 82/82                  |

The before run is the one that matters: row 2's minus at 700-736 with 1152px² of
overlap, its quantity input at 702-734 with 1280px², its plus at 700-736 with
1152px², every centre inside the viewport, and `elementFromPoint` returning the
bar rather than the control. Painted over, not merely adjacent.

**Declared cost.** At 390 the bar now rests at 1208-1370, below the 844 viewport,
so the pay button is one scroll away at rest. Accepted by the reviewer on the
grounds that the shipped surface is the desktop counter and the bar is sticky
from 640 up.

---

## 2. The running total was not on screen at rest at 390

**Problem.** Consequence of item 1: the amount a cashier reads after every item
sat 391px below the fold in S3 and 436px in S6.

**Solution offered.** Carry the running total in the cart card's header at narrow
width only, from the same computed value the bar renders.

**What was applied** (`6e958f3`). A `sm:hidden` line in the cart card above the
scroller, reading `الإجمالي` and `formatMoney(netTotal, currency)`, plus a
mandatory assertion: the header's string must equal the bar's, compared in full
including the currency, and the run refuses the pack otherwise. At 1440 the node
is present with `display:none`; the accessibility tree announces one total there
and two at 390 (measured with `HARNESS_AX`), and a hydration flash of no total at
390 was judged worse than an inert node.

**Evidence.** S3 at 390: header amount at 403-426, 441px above the fold, 0px²
overlap with the bar at both card scroll positions (card scrollTop 0 and 358).
Behavioural proof, driving the row's own controls: 316.25 → plus on a line whose
unit price is 12.50 → 328.75 (delta +12.50, header equals bar) → delete that line
whose total is 37.50 → 291.25 (delta −37.50, header equals bar). S5 repeats it at
unit 34.00 and line 68.00.

**Cost.** 0 rows and 1px of the cut row: fully visible rows 1 before and after,
row 2 cut at 197/217 before and 198/217 after.

---

## 3. The pay button announced no amount

**Problem.** Its accessible name was `دفع (F4)` at both widths. Tabbing straight
to pay is the common path and it arrives at the moment of committing.

**Solution offered.** Carry the amount in the button's accessible name.

**What was applied** (`3278576`). A visually hidden span inside the button rather
than an `aria-label`, so the visible label stays a substring of the name and no
translation key was added.

**Evidence.** Read from the accessibility tree, not the DOM: `دفع (F4) —
الإجمالي: 316.25 ج.م` at 390 and the same at 1440. Side effect declared: nodes
whose text contains the amount went 4 → 9 at 390 and 2 → 7 at 1440, because the
name now contains it; those are StaticText/InlineTextBox pairs inside one name,
and the live-region announcement count stayed 1.

---

## 4. The parked-sales dialog was clipped at 390

**Problem.** A 576px six-column table inside a 308px wrapper inside a 358px
dialog, clipping customer, items and total.

**Solution offered.** Stacked cards below `sm`, table unchanged from `sm` up.

**What was applied** (`9923a0e`). One `renderActions` function feeds both
layouts, so a button cannot exist in one and be missing from the other.

**Evidence.** S11 at 390 with two parked sales: dialog 203-641, height 437,
`clientHeight` 435 = `scrollHeight` 435, so it does not scroll; card 1 at 272-440
and card 2 at 448-616, both 308px wide, 8px apart, both inside the dialog and the
viewport; each card carries label, customer, `الأصناف` 1 and 2, `الإجمالي` 12.00
and 68.00 ج.م, `وقت التعليق` اليوم 11:00 ص and 9:15 ص, and both actions. The table
is `display:none` there. At 1440 the table renders both rows at 718px inside a
768px dialog and the cards are `display:none`; focusables in the cards are empty
at 1440 and in the table empty at 390, so the hidden layout is out of the tab
order both ways. The second parked sale was added to the fixture for this: a
stacked list with one row cannot show whether rows separate.

**Cost.** One arbitrary value was introduced and removed: `rounded-md` from the
theme scale instead of `rounded-[var(--radius-md)]`, which is why the design gate
reads 246/246 rather than 247/246.

---

## 5. The blocking sentence existed twice, both live

**Problem.** S5 carried the same sentence in a polite status at the top of the
page and an alert inside the cart. At 1440 the second sat 392px below the first
in the same viewport; at 390 it was 3875px down with twenty rows above it, so it
could only speak from off screen.

**Solution offered.** One live copy. Keep the in-cart text because it names the
lines, but stop it speaking.

**What was applied** (`ddca3b8`). The in-cart banner loses `role="alert"` and
keeps its border, colour and text. Both state assertions now require exactly one
live copy and fail the pack on a second.

**Evidence.** S3 and S5 at both widths: `liveCopies` 1, banner top 244 at 390 and
235 at 1440, in view. The assertion went red on its first version, at 3875 and
1556, which is how the second copy was found.

---

## 6. Announcements, and the S13 transition

**Problem.** Nothing in either set changed the blocking sentence while the page
was open, so no evidence existed that the region speaks rather than merely
existing.

**Solution offered.** A state whose block clears while the page is open, and a
sidecar that counts what fires.

**What was applied** (`ab146cd`, `3225aad`, `ed00c4a`, `3cc5e1b`). S13: two lines,
one clear and one with no stock, blocked at first paint; the sidecar removes the
short line and records the transition. The sidecar records, per region: role,
text before, text after, whether it was in the viewport when it mutated, the
mutation type, and the body-wide count as a labelled diagnostic.

**Evidence.** S13 at 390 and 1440: before one live copy with
`لا يمكن إتمام البيع: 1 صنف بلا رصيد كافٍ (فيتامين د 5000 وحدة)` at top 244, in
viewport, pay disabled, in-cart copy present; after 0 live copies, pay enabled,
in-cart copy gone (so it does not go stale). `announced` 1, mutation types
`childList` and `characterData`, pay state changed in the same frame. The total on
one increment: 110.75 → 123.25, announced 1, region polite, before null, after
`الإجمالي: 123.25 ج.م`, in viewport at top 375, restored afterwards.

**Scope of that evidence, stated so nobody inherits more than it proves.** The
transition was produced by removing a line, so it shows the sentence speaking when
a line disappears, not when a line stops being short. The reverse direction - a
clear line becoming blocked - is measured on the page further down, in the section
on the blocking notice's reflow, and the numbers there are its record. It is not
open, and it was never in the open list at the end of this document.

---

## 7. The stock guard: measured, tested, and proved biting

**Problem.** Whether a quantity past available stock blocks the sale. Two of my
own probes had said no, both wrongly: one incremented a medication with no entry
in the stock map, the other clicked a button reference held across a React
re-render.

**What the guard reads.** `stockByMed["${branchId}:${medicationId}"]`, a per-branch
map of available smallest units from `GET /api/v1/pos/stock`
(`apps/web/src/lib/api.ts:949`), merged in `mergeStockMap` and compared in
`computeStockIssues` as `neededMilli > availableMilli` after converting both by the
line's `smallest_unit_factor`. Not the catalogue's `on_hand`.

**Evidence.** S6 at 390 with the map saying 12 for m1: quantities 9-12 clear with
pay enabled; at 13 the page blocks, the line reads
`الكمية غير كافية في المخزون (المتاح: 12 علبة)`, the sentence appears and pay is
disabled. One past available, no lag.

**Tests** (`b57db78`, `69e9c08`): the guard moved to
`apps/web/src/app/(app)/pos/stock-issues.ts` with eight tests. Proved biting by
replacing the comparison with `false`: 4 failed (one-past-blocks,
names-the-available-quantity, the smallest-unit conversion, two-lines-summed) and
3 passed (equal-passes, unknown-stock, per-branch), so each assertion tests its
own thing rather than all failing together. The multi-unit test: a line sold in
strips of ten, three strips against 29 tablets is blocked and against 30 is not,
and the reported figures are `availableSmallest` 29 `قرص` and `availableFormatted`
2.9, in strips.

**Server side, which is what makes the family honest.** The sale endpoint
validates stock itself: `services/sales_service.py` selects active non-expired
batches with quantity > 0 ordered by expiry and `with_for_update()`, sums them,
and raises `E-STK-001` (409) when short, or `E-STK-002` when the only stock is
blocked. Inside the sale transaction, so two terminals cannot both take the last
box. `tests/test_skeleton_sale.py::test_insufficient_stock_persists_nothing`
asserts the refusal and that no invoice, no stock movement and no batch change are
persisted; `tests/test_audit.py` asserts no `invoice.created` audit row is written.
The browser guard is an early warning; the server is the last line of defence.

---

## 8. Stock has three states, and an unchecked line says so

**Problem.** With an unknown line, pay was enabled and the blocking sentence was
silent, so the enabled button was the whole signal. And a slow stock response left
every line marked unchecked, which trains a cashier to ignore the cue.

**Solution offered.** Three states: CHECKING while the first answer is in flight
(one cart-level line, no per-line cues), UNKNOWN only after an answer resolved and
the medicine was absent (dashed per-line cue plus a sentence naming the line),
KNOWN (no cue). The unchecked sentence is a separate sentence with a separate
meaning: it never says the sale cannot complete.

**What was applied** (`69e9c08`, `d538caf`). `stockIssues` carries
`pending` and `unknown`; the page tracks which ids have a resolved answer; one
stock-status region has three states and one voice; the cue is a dashed border
plus the word, so it does not rely on colour alone.

**Evidence.** S6 at 390 and 1440 with the stock response held back six seconds:
at paint the notice reads `جارٍ التحقق من الرصيد` with 0 cues; after the map
lands, the notice reads `لم يتم التحقق من رصيد: باراسيتامول 500 مجم 20 قرص. راجع
الرف قبل البيع` with 1 cue, one mutation inside the region across the whole
sequence, so it is announced once. The cue's border style is `dashed` and the
clear row beside it carries no cue at all.

**Deferred, then applied - and this paragraph was the log's own contradiction.** When
the cue first appeared at 390 it moved row 2 down 30px and the pay button down 11px (at
1440 the row moved 16px and pay did not move). That was deferred, with the fix named: reserve
the cue's line in the row so nothing moves, then re-measure. The fix was applied in item 11
and measured, and this paragraph kept saying "not yet applied" after it had been - a
deliverable disagreeing with itself about what was applied, which is worse than the page
defect because it is the thing a reader trusts instead of the page. Corrected here: applied,
and at `d7a93ad` S14 measures `rowTopsDelta [0,0]`, `rowHeightsDelta [0,0]`, `payTopDelta 0`,
`noticeHeightDelta 0`, `docHeightDelta 0` at all four variants.

---

## 11. What moves when the screen changes state, and what must not

**Problem.** Two different things were being judged by one rule. The stock cue is
transient: a line that was being checked becomes a line whose stock is not
confirmed, while the cashier's finger is still on the plus button. A blocked sale
is a state change: the sale was completable and now it is not.

**Measured.** The cue's appearance, before the fix: row 1 grew 29px at 390 (163 to
192), row 2 moved 49, the pay button moved 30, and the unchecked notice grew 19
because it named the line. After the fix (`b4b6244`): every one of those is 0 at
390 and at 1440, asserted in state S14 by holding the stock answer back six
seconds so the assertion can see the page before and after. Removing the reserve
turns that assertion red with row 1 +32, row 2 +33 and the pay button +11, which
is the same defect the checklist recorded, now caught by the pack instead of by a
probe.

**The fix, and its cost.** The cue is a word, not a colour, and at 390 the name
line has 32px free against the cue's 121, so it cannot join that line. The name
cell reserves the cue's line at narrow width: every cart row at 390 is 195px at
rest instead of 163. At 1440 nothing is reserved, because the cue fits on the
name's own line there. The reserve is a magic number (72px = 39 name line + 8 gap

- 25 cue) and magic numbers drift, so S14 fails if the cue ever outgrows it. The
  unchecked notice also stopped naming lines and now counts them
  (`لم يُتحقَّق من رصيد صنف واحد. راجع الرف قبل البيع`), which keeps it at 19px in
  both the checking and the unchecked state; naming them cost a second line at 390
  and moved everything below by 19.

**The blocking notice reflows the page, by decision.** Measured on the reverse
transition in S11: at qty 12 the sale is clear, one press takes it to 13 and the
sale blocks. At 390 the notice is 38px tall and moves the card, both rows and the
pay button by 42px; the pressed row grows another 22px because its own warning
appears inside it, so the plus button under the finger moves 64. At 1440 the
notice is 19px, the card top does not move at all, rows move 23 and the pressed
row grows 14, so the plus moves 30. Isolated by removing the notice from the flow:
its own share is 42 at 390 and 23 at 1440.

The decision: a transient cue must not move anything, and a change of state may.
Reserving the notice's line would cost 42px on every cart at every moment to
avoid a shift that happens once, and it would not stop the finger moving anyway,
because the pressed row grows 22px of its own. So the notice keeps its place in
the flow, the numbers above are the record of what that costs, and L9's reserve
exists because that cue is the one that appears under a finger without the screen
changing state.

---

## 9. The shell re-rendered a hidden strip 50,000 times

**Problem.** Found by the announcement sidecar: 50,110 childList mutations in
about 1.5 seconds on one node, `div.hidden.items-center` in the shell header, an
11-child subtree holding the workspace tab strip, hidden at 390. 9 at 1440.

**Cause.** `src/components/top-menus.tsx` measured the strip's fit inside a
`ResizeObserver` on the strip's parent and called `setFitCount` from it. Below
`md` the strip is `display:none`, so its items measure 0 wide, but the parent is
still laid out at 44px: with all eleven menus rendered the widths summed past 44
and the count dropped to three, and with three rendered the other eight measured 0
and the count went back to eleven. Measured on the strip's own children, 24
samples at 390 alternated 3, 11, 11, 3, 11, 11 while the parent width stayed 44;
at 1440 every sample was 11 with the strip 927 wide.

**What was applied** (`a28b8e1`). A strip that is not laid out has nothing to fit:
it shows every menu and stops measuring, and `available` now comes from the list's
own `clientWidth` rather than its parent's.

**Evidence.** Same sidecar, same state: body-wide 50,119 → 9 at 390, 9 → 9 at
1440; inside live regions 1 and 1 in both runs, so the announcement was never part
of the noise.

---

## 10. The screen counted its own nouns, and counted them wrong

**Problem.** At two blocked lines the page notice said `2 صنف` and the in-cart
banner said `2 أصناف`. Both are wrong at two, and neither is the only wrong
count: Arabic counted nouns take four forms, so any fixed noun in a template is
wrong in three of the four bands.

**The four bands.** One takes the singular with the numeral: `صنف واحد`. Two
takes the dual and no numeral at all: `صنفان`. Three to ten takes the plural
genitive after the numeral: `3 أصناف`. Eleven and up takes the singular
accusative: `11 صنفاً`. A verb never stands in front of the numeral subject, so
the sentence is not `تحتاج 3 أصناف` but `3 أصناف بحاجة إلى…`.

**What was applied** (`1219753`). `src/lib/arabic-count.ts` exports
`counted(n, LINES, locale)` and the `LINES` noun set; it is the only place a
counted noun is spelled. Both stock sentences take the phrase, not a count:
`pos.insufficient_stock_banner` is `لا يمكن إتمام البيع: {lines} بلا رصيد كافٍ
({items})` and `pos.insufficient_stock_rollup` is `{lines} بلا رصيد كافٍ. راجع
الرف أو اختر بديلاً`. English keeps two bands through the same helper.

**Evidence.** `src/lib/arabic-count.test.ts` asserts the helper at 1, 2, 3, 4,
10, 11 and 25 in Arabic and at 1, 2 and 11 in English, five tests, all green in
the full run (75 files, 478 tests). On the page at 390, S3 renders the dual in
both places: notice `لا يمكن إتمام البيع: صنفان بلا رصيد كافٍ (أموكسيسيلين 500
مجم، فيتامين د 5000 وحدة)` and banner `صنفان بلا رصيد كافٍ. راجع الرف أو اختر
بديلاً`, with `carriesVerdict: false` still asserted on the banner. Travel in the
cart went 358 → 335 → 313px across the three copy changes, because the shorter
sentence takes two lines instead of three; last row bottom 742 against the card
bottom 819 at card end.

**The gate rule, and proof it bites.** `check:i18n` now fails any Arabic value
where a numeral or a `{count}` placeholder is followed by a counted noun
(`صنف`, `أصناف`, `عنصر`, `عناصر`, `وحدة`, `وحدات`, `عبوة`, `عبوات`, `قطعة`,
`قطع`). Reintroducing `تحتاج {count} أصناف مراجعة الرصيد` in place of the
roll-up string turned it red twice over: `token mismatch for
pos.insufficient_stock_rollup: ar=[count] en=[lines]` and `Arabic string counts
a noun itself (use the counted() helper): pos.insufficient_stock_rollup ->
أصناف`. Restoring the string returned the gate to green.

---

## Copy list: the counted-noun sweep, not swept

The reviewer's scope for this round was the banner and the notice. Every other
surface that shows a count is listed here and left alone, so the next round has a
list rather than a hunt. The gate rule above holds all of them to the four bands;
none of them carries a numeral in front of a noun today, which is why the gate is
green.

19 keys take `{count}` in Arabic. Two of them are already visibly wrong and are
the first to fix:

- `alerts.msg.missing_location` — `يوجد {count} من الأصناف بمخزون بلا مكان
مسجل`. A verb in front of the numeral and one plural form for every count.
- `parked.line_count` — `أصناف: {count}`. A bare plural label, so it reads as the
  same word at one as at eleven.

The rest take a count beside a label that is not a counted noun, which is why
they are not defects: `trust.review.headline`, `trust.coverage.gap_chip`,
`health.external_pending`, `compliance.services_pending`,
`alerts.banner_urgent`, `alerts.msg.ereceipt_backlog`,
`alerts.msg.tt_report_failed`, `notifications.unread`, `parked.count`,
`setup.catalog.quarantined`, `setup.catalog.deduped`,
`setup.catalog.conflicts`, `supplier_ledger.payments_count`,
`reconcile.unanswered_notice`, `tills.line_config_allowlist`,
`tills.line_registry_ok`, `tills.line_apply_value`.

---

## 12. What the harness evidence does not prove, found by running the API suite

The merge brought 114 commits of backend work and the eleven web gates never ran a
single API test. The first execution found two defects the gates could not see: a
`pg_restore` that could not run because a migration's function body called
`arabic_search_fold` unqualified under a pinned search_path, and a POS search
endpoint that raised `NameError` on every row it returned. Both are fixed
(`44aa1e1`, `c523cf3`).

The second one matters for this round's evidence. Every S2 capture was rendered
from the harness, and the harness replaces `window.fetch` with a fixture router:
`/api/v1/pos/search` answers from `harness/fixtures.ts` with a literal
`match: 'exact'`, so `search_pos_catalog` never ran in the browser. So the S2
frames and the L2.2 chip finding are evidence about how the screen renders a given
response, and they are not evidence that the server produces it. That was true
before the merge and it is true now; the broken endpoint is what made it visible.

The rule: a capture proves the screen, not the endpoint. Anything that depends on
what the server returns needs an API test, and until today there was nowhere for
one to run.

---

## Still open at the time of writing

- The cue-appearance shift (item 8), fix designed, not applied.
- The A/B control probe is not yet a permanent pack check; it runs as a probe.
- The tab walk does not yet print a row index or count tabbable rather than
  focusable, and row rects do not yet include the 12px border-spacing.
- S2's assertion counts panel children rather than result buttons.
- The S3 scroll-0 and card-at-end pair is shot at `1219753`; the full re-shoot
  across every state is still owed.
- The counted-noun sweep: 17 keys listed above, two of them already wrong.
- S6 has no at-end state to score: 2 rows against a 384px box, travel 0. Scored at
  rest only, by design.

---

## 13. The builder-side ledger for round 2

This section is the builder's own account, not the round's verdict. The round closes when
the reviewer's table over the eleven states says it does, and if its table disagrees with any
cell here, the disagreement is settled on the evidence rather than by seniority. What follows
is what the builder changed, what it deferred and why, and what it closed as by design - the
material the reviewer's table is checked against.

The set this ledger refers to is 44 frames at `d7a93ad`, light and dark at 390 and 1440, every
pack carrying its own commit. The sections above were written as the round went; this
section says what happened to every item that was open when it ended, because a round
does not close with an item in a third state.

### Fixed in this round, with the measurement that closed it

**The undo bar was above the viewport at 390** (`067e690`). The bar is anchored above the
totals bar, which is sticky from `sm` up and in flow below it, so at narrow width a delete
left the recovery for the screen's one irreversible action at the end of a long page:
measured `{"ok":false,"top":-123,"height":115,"inView":false}`. Below `sm` it is now a fixed
bar at the viewport bottom, the same rule the totals bar already follows at `sm` and up.
Re-measured: `{"ok":true,"top":717,"height":115,"inView":true}` at 390, `top 826, height 62`
at 1440. The assertion was not changed.

**The reason a sale failed did not survive the scroll to pay** (`0bffe59`). S12's `hitPay`
turned out not to be a click at all but `document.elementFromPoint` at the pay button's own
centre, and at 390 that centre is 1405px down the page, outside the viewport, where the call
returns null. Instrumented, then fixed as a layout rule rather than as an assertion: at 390
the totals bar carries the failure line, at 1440 the banner already satisfies it. The rule now
travels in the pack in its own words - "the reason for the last failure is visible at the
moment the pay control is reachable" - and the pack records which way it was satisfied
(`reasonVia`: `totals bar line` at 390, `banner` at 1440).

**The cue appearing no longer moves anything.** Section 8 deferred this with the measurement
that the cue moved row 2 down 30px and pay down 11px at 390. S14 is now a gating assertion
rather than a probe: it snapshots row rects, the pay button and the notice, waits for the cue,
and requires every one of them to be where it was. At `d7a93ad`, at all four variants:
`rowTopsDelta [0,0]`, `rowHeightsDelta [0,0]`, `payTopDelta 0`, `noticeHeightDelta 0`,
`docHeightDelta 0`. The deferral is closed as fixed, and the assertion now fails if it returns.

### Evidence faults fixed

**A run that wrote nothing reported success** (`76b1de7`). The harness now exits non-zero and
names the page and state it was asked for when a run writes zero captures. The cause of the
zero-pack runs was measured, not guessed: 1,361 chrome processes had accumulated as zombies
reparented to PID 1, load average was 10.5, and chrome took 92,385ms to come up in a run
before cleanup; after cleanup it came up in 3,671ms. The instrument was not lying, it was
starved.

**A state that cannot exercise the whole transition says so in its pack** (`d7a93ad`). S13 can
produce blocked -> cleared; cleared -> blocked is what the fixtures cannot make. The caveat is
a field in the pack, so a frame of the banner cannot be read as evidence for a transition it
did not exercise.

**The full re-shoot owed by section 12 is done** at `d7a93ad`: eleven states, four variants
each, 44 frames.

### Deferred to round 3, each with its reason

- **S2's assertion counts panel children rather than result buttons.** Deferred because
  changing what the assertion counts changes what every S2 frame means, and the closing set
  was captured under one instrument version. Re-cutting it mid-round would put two instrument
  versions inside one set. Round 3 opens with it.
- **The tab walk does not print a row index, counts focusable rather than tabbable, and row
  rects miss the 12px border-spacing.** Same reason: it is one instrument change, and it must
  land before the next set is captured, not during a set that is being scored.
- **The A/B control probe is a probe, not a permanent pack check.** The unproven thing it
  guarded is now labelled where a reader will meet it: S13's pack carries the caveat. Making
  the probe permanent is a round-3 instrument change.
- **The S3 scroll-0 and card-at-end pair is not re-shot at this commit.** The only copy on disk
  is `S3-pos-cart-scrollcardend-narrow-light`, whose pack is stamped `b4b6244` while its own
  printed footer reads `1219753`; its provenance is disputed and it is excluded from the
  closing set. Re-shooting it needs its own `HARNESS_SCROLL` run at the closing commit, which
  is round 3's first capture.
- **The counted-noun sweep's two known-wrong keys are not fixed**:
  `alerts.msg.missing_location` and `parked.line_count` are unchanged at `d7a93ad`. They are
  outside the reviewer's scope for this round, which was the banner and the notice, and the
  sweep exists so round 3 has a list rather than a hunt. Round 3 fixes both through the counted
  helper and re-shoots the two surfaces.

### Closed as by design

- **S6 has no at-end state to score**: 2 rows against a 384px box, travel 0. It is scored at
  rest, and the pack says so.
