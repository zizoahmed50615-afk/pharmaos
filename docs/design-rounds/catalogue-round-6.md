# Catalogue round 6 - L6: accessibility and performance

Branch `page/catalogue`. Production captures only: `next build` + `next start -p 3100`,
build id `sk2sm893SEqW3vwl96X0g`, commit in every `.pack.json`. Independent review:
unverified. Round verdict: judging pending (no judges; council dispatch answers
"delegate-skills is not installed").

## L0 - capture set and instruments

| Frame / dump            | Path                                | What it is                                                                                                                            |
| ----------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| 1440 a11y dump          | `/tmp/a11y-1440d.json`              | 54 interactive elements, 51 tab stops, headings, landmarks, tree checks, animations, contrast styles, LCP/CLS/long tasks, 200% reflow |
| 390 a11y dump           | `/tmp/a11y-390b.json`               | the same at 390                                                                                                                       |
| focus ring, sort header | `/downloads/r6/focus-1440-tab0.png` | the sort button after the fix, ring rendered                                                                                          |
| focus ring, row action  | `/downloads/r6/focus-1440-tab4.png` | a row's edit button, ring rendered                                                                                                    |
| 768 frame               | `/downloads/r6/w768.png` + pack     | above-the-fold measurement with the 61px header                                                                                       |
| 390 header probe        | `/downloads/r6/w390h.pack.json`     | state of the controls the 390 tab walk did not reach                                                                                  |

**Capture guard installed before this round's frames.** `prod-shot.mjs` now asserts, before
it writes anything, that `location.pathname` is the expected path, that an `h1` contains the
expected text, and that the row count is at least the expected minimum. On a miss it writes
no PNG and no pack, prints the reasons and what it actually saw, and exits non-zero. Proven
both ways in this round: with the real page it reports `guard: pass` and writes the pack;
with `headingIncludes: "لا يوجد"` it writes nothing and reports
`no h1 containing "لا يوجد" (h1: ["كتالوج الأدوية"])` with the body text it found. The login
screen that round 5 captured by accident can no longer become a frame.

## Checks

- **L6.1 Focus - fail, fixed in this round.** The four sortable column-header buttons carried
  no design-system focus indicator: `outline-style: none` from the primitive's
  `focus-visible:outline-none`, and no ring, so the only indicator was the browser's
  `1px auto` fallback in `rgb(16,16,16)`. They now carry the page's own indicator,
  `focus-visible:ring-2 ring-primary-500`, the same as every Button on the page. Measured:
  ring `0 0 0 2px #2563eb`, contrast 5.17:1 against the header fill (white) and 4.94:1
  against the page background (248,250,252), both above the 3:1 bar. Rendered proof in the
  two focus frames. Tab order at 1440: 51 stops in visual order - logo, nine shell nav
  items, branch, notifications, inventory, catalogue search, branch select, four sort
  headers, seventeen row actions. The three the walk did not reach are the logo (it was the
  walk's start, focused programmatically) and the pager pair, which are `disabled` because
  seventeen rows are a single page. At 390: 22 stops in the same order.
- **L6.2 Name and role - pass.** 54 interactive elements at 1440 and 28 at 390, none without
  an accessible name; every control resolves to a native role.
- **L6.3 Headings and landmarks - pass.** Exactly one `h1` (`كتالوج الأدوية`) and no other
  heading levels, so no skipped level. Landmarks: `header`, `nav[الشاشات المتكررة]`,
  `nav[التبويبات]`, `main`.
- **L6.4 Non-text contrast - fail on shared primitives, deferred with numbers.** Control
  borders are `#e2e8f0` on `#ffffff` = **1.23:1** (1.18:1 on the page background), under the
  3:1 bar: this covers `select`, the search field's container and outline Buttons. Focus
  rings are `#2563eb` = 5.17:1, pass. The search field's only focus indicator is a 1px
  border colour change (`#e2e8f0` -> `#2563eb`, 1.23:1 -> 5.17:1) with `focus:outline-none`
  on the input, so it has no ring at all. All three live in `packages/ui` (`Input`,
  `SearchField`, `Button`) and belong to the design-system lane; the page complies as soon
  as they change. Nothing here is fixed from this branch.
- **L6.5 Motion - pass.** `document.getAnimations()` returns nothing at rest; the only
  motion is a 150ms colour transition on hover. No `prefers-reduced-motion` rule exists and
  none is needed while nothing animates or auto-plays.
- **L6.6 Reflow - pass.** At 200% root font size (16px -> 32px) document overflow is 0 at
  1440 and 0 at 390. 83 elements clip at 1440 and 115 at 390; the sample is `truncate`
  spans, the table cells that hold them, and the table inside its card (1294 against 1280,
  the same 26px in-card scroll round 5 recorded). No content is lost that the round-5
  clipping policy does not already account for.
- **L6.7 Performance - recorded, no budget exists.** Production build, cold profile, 1440:
  LCP 520ms, element `H1.text-2xl`; CLS 0.0073 (two shifts: 0.0042 at 469ms, 0.0073 at
  603ms); long tasks 92ms at 376ms and 67ms at 505ms; 13 JS chunks, 310 KB transferred for
  chunks plus 65 KB for the rest = 375 KB; TTFB 33ms, DCL 225ms, load 282ms. At 390: LCP
  412ms, CLS 0, long tasks 83ms and 51ms, same transfer. The only budget recorded in this
  repo is the API's 3.0s report budget, so these numbers are the baseline for round 7 to
  compare against. A second run gave LCP 552ms and CLS 0.0262, so the CLS figure is
  run-to-run 0.007-0.026: recorded as a range rather than a point.
- **L6.8 Tree sanity - pass at 1440, unverified at 390.** No duplicate ids, no
  `aria-hidden` subtree containing a focusable child, no zero-size focusable element at 1440. At 390 the tree check reported no zero-size focusables, but a separate probe found
  the shell's export, import, add-drug and branch controls at 0x0 inside the closed «المزيد»
  menu. Two instruments disagree about the same page, so the 390 zero-size check is
  recorded as an instrument failure, not a pass. It does not affect the page's own controls:
  the ones the walk reached at 390 all have non-zero rects.

## The 61px header row, and the fold at 768

Measured at 768x900 with the header as it now stands: the table starts at y=371, the header
row is 61px, a data row is 97px, and 5 rows are fully visible above the fold with 1 partial.
The 28px the tap-target fix added is 0.29 of a row, so the fold keeps its five rows. That
comparison is arithmetic, not a capture: re-shooting the old 33px header would be the only
way to call it measured, and the arithmetic is unambiguous here (28 < 97).

## Defects found and their disposition

1. Sortable header buttons had no design-system focus indicator (L6.1) - fixed, ring
   measured and rendered.
2. Control borders at 1.23:1 and a 1px-border-only focus indicator on the search field
   (L6.4) - deferred to the design-system lane with the numbers above.
3. The 390 zero-size tree check disagrees with a direct probe (L6.8) - recorded as an
   instrument failure; the instrument is the thing to fix, not the page.

## Suite at this commit

`cd apps/web && npm test` -> see the round-5 figure at `478b81bb`; the catalogue package is
12 of 12 after this round's change, typecheck clean. The four base reds are unchanged:
`pos-cart-scroll-model` x2, `till-z-report.render`, `home-counters`.

## Addendum - the two corrections this round owed, and one new defect

### 1. The dark ring frame was a mislabelled file, not a missing fix

`focus-1440-tab0.png` showed a dark ring because it was not the sort header: the capture
tool named frames by tab index, and the index changed meaning when the walk was changed to
start at the first interactive element, so a later run overwrote the sort-header frame with
a nav link's. Proven by pixel sampling: that file's ring scan is `rgb(16,16,16)`, the browser
fallback, while the row action's is `rgb(37,99,235)`.

Re-shot with a tool that tabs until the named selector is the active element and refuses to
write a frame if it is never reached (`focusshot.mjs`, same guard as the capture tool):

| Element                              | outline                                  | ring                                                       | pixel scan of the frame |
| ------------------------------------ | ---------------------------------------- | ---------------------------------------------------------- | ----------------------- |
| `thead th button[data-catalog-sort]` | `1px none rgb(16,16,16)` (nothing drawn) | `0 0 0 2px #2563eb`, box-shadow `rgb(37,99,235) 0 0 0 2px` | `rgb(37,99,235)`        |
| `tbody tr button` (row action)       | `1px none rgb(15,23,42)` (nothing drawn) | `0 0 0 2px #2563eb`, box-shadow `rgb(37,99,235) 0 0 0 2px` | `rgb(37,99,235)`        |

Both are the same token, `#2563eb`, 2px, `:focus-visible` true, and both frames render it.
Frames: `/downloads/r6/focus-sort-header.png`, `/downloads/r6/focus-row-action.png`.

### 2. The tree check now says which question it answers

L6.8 asked "is there a zero-size FOCUSABLE element" and the probe asked "is there a zero-size
element". Both answers were right and were being read as each other. The check now reports:

- `zeroReachable` - zero-size elements that pass the focusability test (not disabled,
  `tabIndex >= 0`, not `display:none`, not `visibility:hidden`). At 1440: **0**. At 390: **0**.
- `zeroSizeAll` and a named `closedMenuGroup` - every zero-size control with the collapsed
  container it sits in. At 1440: 6, in `div.md:hidden` (the mobile menu button) and three
  closed `details.relative` popovers plus the branch label. At 390: 32, in `div.hidden` /
  `nav.hidden` (the collapsed shell navigation and tab strip) and the hidden table columns.
  They are expected, they are named, and they are not reported as an absence.
- The Tab walk is the second witness: every stop it reached at either width had a non-zero
  rect (51 stops at 1440, 22 at 390).

### 3. New defect: at 390 the other three sort keys are unreachable

Found while naming the closed-menu group. At 390 the table renders only the name column
(`display: table-cell`, 212px, sort button 196x44) and the actions column; the company,
stock and price headers are `display: none`, so their sort buttons are `0x0` and cannot be
reached by keyboard or pointer. There is no alternative sort control at that width
(`select` elements on the page: four branch selectors, no sort select). So a phone user can
sort by Arabic name only, while the round-1 contract makes four columns sortable.

Disposition: fixed in round 7 with a labelled sort control that exists at 390 and offers the
same four keys and the direction, so the contract holds at both widths. Recorded here
because the instrument found it, not because round 6 looked for it.
