# Popover — evidence pack

Branch `design/primitives`. Tip for this pack: **c017c99** (round five). Primitive:
`packages/ui/src/popover.tsx`. Criteria and decisions: `packages/ui/src/popover.rounds.md` (frozen at
42c28ca, R1.8a appended after the freeze at 29e2f2e). Tests: `packages/ui/src/popover.test.tsx` (15).

Written for a reader who wants to know what was measured rather than what was intended. Where a number
is missing, section 7 says why.

---

## 1. What this is, and what its absence cost

`Popover` is a panel anchored to the control that opened it: non-modal by definition, placed against
the viewport, layered above the thing that opened it and below anything that opens over it, capped so
it never leaves the screen, and closed by the same rules that decide where it paints.

Three failures put it on the list:

1. **The POS alternatives panel** was hand-rolled per screen with no Escape, no click-away and no
   relationship to its trigger: the panel floated near the button and the only way out was to pick
   something.
2. **The panel clipped by its container.** The design route renders one inside a box with
   `overflow: hidden` and the panel is cut off at the box's edge.
3. **The panel off the screen edge.** A trigger near an edge had nowhere to put its panel. At 390 that
   is most of the header.

---

## 2. The criteria, frozen before the build

Quoted from `popover.rounds.md`. Twelve criteria and R2.0, frozen at 42c28ca; R1.8a appended after the
freeze with its reason, and R1.13 was part of the freeze.

| #     | Criterion                                                                                               | Evidence       |
| ----- | ------------------------------------------------------------------------------------------------------- | -------------- |
| R1.1  | The trigger states its state: `aria-expanded`, `aria-controls`, `aria-haspopup`                         | DOM            |
| R1.2  | The panel is named, from the trigger's own label                                                        | DOM            |
| R1.3  | The trigger toggles it and leaves focus on the trigger                                                  | B              |
| R1.4  | Escape closes it from anywhere inside and returns focus                                                 | B              |
| R1.5  | A click outside closes it; a click inside does not                                                      | B              |
| R1.6  | It is anchored to its trigger, within a token's gap, both widths, both directions                       | DOM + capture  |
| R1.7  | It never leaves the viewport; at 390 it stays anchored and caps; the content scrolls inside             | DOM + capture  |
| R1.8  | An ancestor's `overflow: hidden` does not cut it                                                        | capture + DOM  |
| R1.8a | It is never silently clipped: a containing-block ancestor throws a named error in development           | behaviour      |
| R1.9  | Its width is a token or a prop; content wraps inside it                                                 | source + gate  |
| R1.10 | It stacks where it belongs: above a drawer's panel inside one, below an open drawer's scrim on the page | capture + DOM  |
| R1.11 | Choosing an item closes it (menu) and returns focus                                                     | B              |
| R1.12 | Its content meets the contrast floor against the PANEL's own surface, both themes                       | rendered sweep |
| R1.13 | It closes rather than follows when the page scrolls or the layout shifts                                | B + capture    |
| R2.0  | Reading order inside the panel                                                                          | image          |

**The four decisions that settled it** (owner's answers, recorded in the file): never modal, no trap;
the role comes from the content (`menu` or `dialog`, default `dialog`); at 390 it stays anchored and
caps rather than becoming a sheet; the role decides whether a selection closes it. And it is
`position: fixed` rather than portalled, with R1.8a as the guard that a portal would have hidden.

---

## 3. Every round

| Round | Tip     | Council               | What it was                                                                                                                                                                                                                                                                                                                                                                                                                 | Verdict                                         |
| ----- | ------- | --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| 1     | 29e2f2e | 10, 9, 9.1 — **9.37** | Anchoring, viewport, contrast and reading order landed first time. Three findings: the trigger did not look like a trigger, the elevation was one-sided, the width never met its content                                                                                                                                                                                                                                    | kept                                            |
| 2     | ffe67e5 | 10, 9, 9.4 — **9.47** | The chevron and expanded state; a four-sided elevation token; content-sized width; and a VERTICAL FLIP the frames found, because a trigger near the bottom of a sheet opened its panel off-screen                                                                                                                                                                                                                           | kept                                            |
| 3     | 9a9809f | 10, 9, 9.6 — **9.53** | A theme-aware trigger surface; a fade at the clipped edge; a minimum panel height; and the LAYER ORDER the frames found, where a page popover painted above the drawer's panel                                                                                                                                                                                                                                              | kept                                            |
| 4     | 1c2b057 | 10, 9, 9.6 — **9.53** | A bottom padding, the panel's own surface, and a drawer closing a stale popover. Its evidence was defective in three ways: the padding had no frame behind it, the light surface was still seven levels off white, and the tall frame was the PREVIOUS ROUND'S FILE - the seats caught it by comparing hashes                                                                                                               | kept, with its evidence repaired in round five  |
| 5     | c017c99 | 10, 9, 9.6 — **9.53** | The outer box now carries the surface, the ring and the fade with the scroll container inside it, so the padding clears the fade; the light step #eef2f7; the re-shot tall frame with proof by hash; the forced-scrim pair; and the inner-scroll defect. Same numbers as rounds three and four, and two evidence defects still open: the forced frame showed a state a person could not be in, and the top edge had no fade | kept, two evidence defects carried to round six |
| 6     | 2b6becf | 10, 9, 9.6 — **9.53** | Both evidence defects repaired: the forced frame is reached by a REAL trigger click with only the close-on-layer rule suppressed, so the panel anchors to its trigger instead of painting over it; and the fade is conditional at both edges, shown in one frame with the list scrolled to its middle                                                                                                                       | **kept - primitive closed**                     |

Round six is the primitive's closing score. It is not round five with better photographs: the anchor
now comes from a real trigger click and the fades are conditional at both edges, which are changes to
the thing rather than to the evidence.

The round-four dip is not a dip in score but in evidence: the number was identical to round three
because one of the five frames was the previous round's file. The seats compared hashes and said so,
which is the only reason it did not close on a claim no frame supported.

---

## 4. The noise measurement

Three judges, same frozen criteria, images only. Kept only on strict majority with no judge dropping
beyond the noise. The judges are independent instances of the same system, given frozen criteria and
images and nothing of the author's reasoning, commit messages or earlier verdicts. No third-party model
was involved.

**The noise figure here - 2.0 per criterion, 1 point overall - was measured ONCE, on DataTable**, whose
calibration round had three judges score the same frame set and spread 1.0 overall. Drawer then stated
it as "the same as DataTable's", and this pack carried the same number again. It is therefore a constant
inherited across three primitives, not a measurement of this one, and the wording above it in earlier
copies of this section implied otherwise. POS re-measures it at its round zero, on its own evidence, and
carries the measured figure; if that spread is wider than 1.0 overall, then some of what was called a
keep on Drawer and Popover was inside the noise, and that is a fact about those two primitives rather
than about this page.

---

## 5. Measured numbers

| Fact                         | Value                                                                                      |
| ---------------------------- | ------------------------------------------------------------------------------------------ |
| Panel at 390, capped         | x68 to x355 on a 390 viewport, both page margins kept                                      |
| Panel width                  | content-sized between 12rem and min(20rem, viewport − 2 × page margin)                     |
| Panel surface, light         | `#eef2f7` = rgb(238,242,247) against a white page and a white drawer panel                 |
| Panel surface, dark          | `#1b2437` against the drawer's `#111827`                                                   |
| Trigger surface              | `#f1f5f9` light / `#1a2338` dark - one value measured 1.03:1 in dark                       |
| Layer scale                  | page popover 45, drawer overlay 50, popover inside a drawer 60                             |
| Minimum capped height        | 160px (about two rows plus padding)                                                        |
| Contrast sweep, popover-open | 4 rows, **790 text nodes**, 0 below 4.5:1, floor 4                                         |
| packages/ui                  | **57 tests across 7 files** (16 popover, 17 drawer, 1 shared, and the rest of the package) |

---

## 6. The behaviour pass

In `popover.test.tsx`, asserted rather than seen: the role from the content and its default; focus
moving into the panel; Tab off the end closing it; closing on page scroll; staying open on an INNER
scroll; the containing-block guard throwing through a transformed wrapper; the content-sized width and
the pinned width; the four-sided elevation; the panel's own surface; closing when a layer opens above;
and, end to end, a Drawer opening closing a page popover.

---

## 7. What this primitive does not cover

**Three of these are the same shape, and the shape is the point: each is a guarantee the current
instrument cannot observe, so each is written down here rather than tested.** The layer counter
duplicated by the bundler, the fade's contrast, and the minimum-height overlap are all real, all
bounded by what the sweep can see, and all stated in words for that reason. A test that passes for the
wrong reason is worse than a named limit.

- **The fade's contrast is not measurable by the sweep.** The sweep cannot tell a mask from a lighter
  text colour. The rule is geometric instead: the fade dims only content the container has already
  clipped and stops at the first complete row, so the contrast floor is measured on fully-visible rows
  only. Rule and reason: `scroll-edges.md`.

- **Nested popovers** (a menu opening a submenu). Own round if a screen needs it.
- **Reduced motion.** No transition today; when one is added it becomes a criterion.
- **Print.** Round seven of the page programme.
- **A drawer shorter than about 160px of content** will have a popover overlap its own header. The
  primitive prefers a readable panel to an unclipped one, and says so here rather than hiding it.
- **A containing block above the trigger** is caught in development only. A production build with a
  transformed ancestor will clip the panel silently - the guard is a development guard by design.
- **A screen reader's virtual cursor** was not exercised; the ARIA is asserted, not heard.

---

## 8. Defects and instrument faults, in the order a pharmacy would feel them

**The one that shipped in behaviour: a capped panel closed when it was scrolled.** The scroll-to-close
rule (R1.13) listened on the window in the capture phase, so the panel's own scroll bubbled into it. A
capped panel exists to be scrolled, so every capped panel in the product would have been unusable - and
no criterion would have caught it, because R1.13 asks about the page moving under the panel. A
photograph found it.

**The instrument was wrong six times, and none of them was the code:**

1. **A stale frame presented as new.** Round four's tall evidence was the file from round three, so a
   padding fix had no evidence behind it and a seat scored the thing it was meant to fix as still
   broken. Caught because the seats compared hashes. This is the one that got closest to being
   believed, and it is why every round's attachment list is now checked against the previous round's by
   hash before it is sent.
2. **A module counter duplicated by the bundler.** The Drawer and the Popover were handed two copies of
   the layer counter, so the effect fired, the counter changed in one copy, and the popover never saw
   it. The unit test passed throughout; only the frame showed the difference. The Drawer now also sets
   `data-overlay-open` on the document, and the popover checks both.
3. **An escape hatch that suppressed one of two signals.** `ignoreLayer` bypassed the counter but not
   the document attribute, so the forced-scrim capture came back byte-identical to the closed one.
4. **And then a third reason it stayed shut:** the page's own first scroll closed a panel that opened
   during load. R1.13 doing its job, mistaken for a broken capture.
5. **A programmatic click through `inert`.** The first attempt at the scrim frame clicked a control
   behind the drawer, which a real pointer cannot do - the harness's synthetic click can.
6. **A scroll-to-end that never ran**, because the effect fired before the harness's click mounted the
   panel; the fix was to poll for the panel rather than guess a delay.

The lesson that outlives the primitive: **the capture must run after the build it claims to show, and
the hash comparison is what proves the order was right.** Four of this primitive's real defects - the
vertical flip, the layer order, the trigger surface in dark, and the inner-scroll close - were found by
shooting an awkward state that no criterion asked for. A criterion list is a floor on what to check,
not a ceiling.

---

## 9. After the close: the fade's depth

The seats closed the primitive and, in the same verdict, all three arrived at a rule the primitive did
not yet keep: **the fade may dim only content the container has already clipped, and must stop at the
first complete row.** Seat 3 measured the failure - the mask was a fixed 32px band, taller than the
sliver it hid, so a whole rendered sentence at the top edge sat at about 1.9 to 2.7:1 and read as a
faint line rather than as "there is more above". Seat 2 named the durability risk: the fade cleared the
first complete row by about 4px and nothing bounded either the fade or the row height if a denser row
arrived.

The mask now takes the height of the partial row at that edge, capped at `FADE_BAND` (32px), and there
is no mask where no row is clipped. `measureEdges` in `popover.tsx` is the one implementation; the rule
is stated once in `packages/ui/src/scroll-edges.md`, beside `actions.md` and `bidi.md`, which is where
the layer scale went.

**This change is unscored.** The scores above are round six's, measured on the round-six frames. The
frame that shows the bounded fade travels with this pack as `p6tall-bounded-phone-light.png`
(sha256 `e546ed09...`), tall state scrolled to the middle at 390 light: the clipped row at each edge
is dimmed by its own sliver and the first complete row below and above it is fully legible. It is
attached rather than named by path, because a path in the author's own filesystem is not evidence a
reader can open.
