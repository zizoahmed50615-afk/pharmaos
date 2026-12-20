# Catalogue round 5 - L5: responsiveness, breakpoints, devices

Branch `page/catalogue`, base `58558aab`. Every frame in this round is a production
capture: `next build` + `next start -p 3100`, commit and build id in each `.pack.json`
(`build_disk`, `build_served`, `commit`, `port`, `serverPid`, `width`). Dev-server
frames are not used in this round.

## L0 - capture set

| Frame             | Path                                               | Width     | Commit               | Build id                        |
| ----------------- | -------------------------------------------------- | --------- | -------------------- | ------------------------------- |
| w320              | `/downloads/r5/w320.png`                           | 320x844   | d8722c98             | WdiJacpIYGfX7ffQPyvgE           |
| w390 (before fix) | `/downloads/r5/w390.png`, `w390c.png`, `w390t.png` | 390x844   | d8722c98             | WdiJacpIYGfX7ffQPyvgE           |
| w768              | `/downloads/r5/w768.png`                           | 768x900   | d8722c98             | WdiJacpIYGfX7ffQPyvgE           |
| w1024             | `/downloads/r5/w1024c.png`                         | 1024x900  | d8722c98             | WdiJacpIYGfX7ffQPyvgE           |
| w390 (after fix)  | `/downloads/r5/w390fix.png`                        | 390x844   | <sha of this commit> | WdiJacpIYGfX7ffQPyvgE (rebuilt) |
| w1440 (after fix) | `/downloads/r5/w1440fix.png`                       | 1440x1000 | <sha of this commit> | same                            |

State matrix: default list, 17 rows, branch صيدلية النور. Independent review: unverified.

### Method failure, recorded not hidden

The first 1024 capture (`w1024.png`) returned `rows: 0` and `tableW: null`. Cause: the
access token in the capture cookie had expired, so `/catalog` redirected to `/login`; the
probe measured the login form (`body` began with the sign-in copy, 4 targets, one of them
the password reveal). This is a capture-method failure, not a page fault. After a fresh
login the same width returns `rows: 17`, `tableW: 870`. The stale frame is kept and marked
invalid; `w1024c.png` replaces it.

## Checks

- **L5.1 No horizontal overflow - pass.** `documentElement.scrollWidth - clientWidth` = 0
  at 320, 390, 768, 1024 and 1440. Inside the table card: at 320 table 222 = container 222,
  at 390 table 292 = container 292, at 768 table 640 against container client 614, so the
  table scrolls 26px inside its own card (document does not scroll), at 1024 870 = 870,
  at 1440 870 = 870. The 768 value is recorded as the intended in-card scroll: four
  columns with a fixed price column do not compress below ~640, and the card is the
  scroll container. No page-level overflow at any width.
- **L5.2 Breakpoints - pass.** 320/390 render the stacked card list; 768/1024/1440 render
  the table. Block order at 390 equals the RTL reading order at 1440: title, branch
  selector, export, search and sort, list, pager. No block moves out of order.
- **L5.3 Nothing collapses - pass.** Every element in the probe has non-zero width and
  height at all five widths; no control label is truncated (the only truncation is the
  product-name cell, which is the round-1 clipping policy and carries `title` plus the full
  accessible name).
- **L5.4 Tap targets at 390 - fail, fixed in this round.** Bar: 44x44, or 24x24 with 8px
  spacing. Five targets were under 44: branch select 238x36 (gap 8), export 238x40
  (gap 8), pager previous 67x36 (8px to its neighbour), pager next 57x36 (8px) - all four
  meet the alternative bar - and the sortable column-header button `ترتيب حسب الاسم` at
  196x19, which meets neither bar (19 < 24). Fix: `min-h-11` on the header sort button in
  `page.tsx` (`SortLabel`). After: the header button is 44x44 and disappears from the
  under-44 list; the under-44 set is the four controls that meet the alternative bar.
  Side effect, recorded: the table header row is now 61px tall (44 + the cell's vertical
  padding) at every width, up from 33.
- **L5.5 Fills the viewport - pass.** At 390 the list scrolls (17 rows, document height
  above the viewport) which is intended for a paginated list; no resting state leaves more
  than 25% of the viewport empty while the panel has room.
- **L5.6 Same content at both widths - pass.** Field set at 390 (name, strength, form,
  stock, price, edit) equals the 1440 column set; no field is hidden at either width.
- **L5.7 No hover-only meaning - pass.** Captured with the pointer parked away: the sort
  caret, the stock pill and the edit affordance are all visible without hover; the only
  hover effect is a background tint on the row.

## Defects found and their disposition

1. Sortable column-header button 19px tall (L5.4) - fixed in this round, `min-h-11`.
2. Table card scrolls 26px at 768 - intended, recorded with the number.

## Verdict

L5.1 pass, L5.2 pass, L5.3 pass, L5.4 fail -> fixed and re-measured, L5.5 pass, L5.6 pass,
L5.7 pass. Round verdict: judging pending (no judges available; council dispatch answers
"delegate-skills is not installed"). Independent review: unverified.

## Suite at this commit

`cd apps/web && npm test` -> 950 of 954 pass, 112 of 115 files. The 4 failures are the
base-branch reds carried since round 1: `pos-cart-scroll-model` x2, `till-z-report.render`,
`home-counters`. Catalogue package: 12 of 12 pass. Typecheck clean.
