# Catalogue round 8 - L8: final polish and closeout

Every frame in this round is a production capture from one commit: `d0b95d50`, build
`rYL-gW_ZIVpR7eUPSbcrm`, `next build` + `next start -p 3100`, guard `pass` on every frame,
`hasHmr: false`, 17 rows, document overflow 0 in both themes at all three widths.
Independent review: unverified. Verdict: judging pending.

## L0 - the closeout set

| Frame | Path                             | Width     | Theme |
| ----- | -------------------------------- | --------- | ----- |
| L390  | `/downloads/r8/L390.png` + pack  | 390x844   | light |
| L768  | `/downloads/r8/L768.png` + pack  | 768x900   | light |
| L1440 | `/downloads/r8/L1440.png` + pack | 1440x1000 | light |
| D390  | `/downloads/r8/D390.png` + pack  | 390x844   | dark  |
| D768  | `/downloads/r8/D768.png` + pack  | 768x900   | dark  |
| D1440 | `/downloads/r8/D1440.png` + pack | 1440x1000 | dark  |

The dark theme is a server cookie (`pharmaos_theme=dark`), so the frame is painted dark
before any script runs - it is not a client-side toggle photographed after hydration.

**The guard earned its place in this round twice.** A session token expired mid-shoot and
two frames came back from `/login` with `rows 0`; the guard refused to write them, named the
path it found and the h1 it saw, and the frames were re-shot after a fresh login. That is
the exact failure round 5 shipped by accident.

## The name-cut decision, reversed and re-measured

Round 1's policy kept the strength and replaced everything before it with an ellipsis. At
390 that rendered "أموكسيل 250 مجم 20 كبسولة" as **"… 20 كبسولة"**: the row said the pack
size and not the drug. Reversed on the round-8 decision:

- the cut is now a middle cut: a shortened name, an ellipsis, and a reserved tail;
- the reserved tail is tried as the whole tail first ("20 كبسولة"), and when that would
  leave the name under a third of the width it falls back to the strength run ("250 مجم");
- when neither fits, the name is what stays, because the strength is recoverable from the
  item's own screen and the name is what the reader scanned for.

Measured on the 390 frame after: "أموكسيل 250…", "اموكسيل 500…" - the name and the strength
number both survive, and two strengths of the same drug no longer read alike. **Recorded
limitation:** at that width the unit ("مجم") is dropped with the ellipsis, so the row reads
"250…" rather than "250 مجم". The number is whole, the unit is not, and the English line
underneath carries the full name. Fixing it means a wider name column at 390 or a two-line
name, both of which cost row height the list cannot spare; it is in the deferral list.
Tests: three in `text.test.ts` pin both ends surviving, the name winning when the box
cannot hold both, and a name with no strength keeping its beginning.

## L8 checks

- **L8.1 The 1px sweep - pass.** The closeout frames are uncropped full-viewport captures at
  three widths in both themes; header, list and toolbar edges share their columns (the
  table card, the search row and the sort row all start and end on the same 16px gutters),
  and the probes report no element whose rect escapes its container at any width.
- **L8.2 Optical centring - pass.** Control text is centred by the primitives
  (`inline-flex items-center justify-center`), and the stock pill sits on the baseline of
  its line; the 390 row's "المتوفر 0" and price share a baseline.
- **L8.3 Detail states - pass, with two states recorded as captured in earlier rounds.**
  Hover, focus, active and disabled are in the round-3 and round-6 frames; loading, empty
  and error are in round 3's state set (`r3-states/`); 20 items is not reachable on this
  seeded branch (17 rows) and is recorded as not-applicable with that reason; the
  60-character name is the 79-character fixture row, captured in `r1-clip3/`.
- **L8.4 Number format - pass.** One rule: grouped, two decimals, currency in the heading on
  the desktop column and `formatMoney` in the phone row; `0` is a real answer and is drawn
  as a danger badge. The seven-figure case is covered by the format tests, not by a seeded
  row - recorded.
- **L8.5 Nothing provisional - pass.** No placeholder copy, no TODO in the page, no raw id
  on screen; the only Latin on the screen is the English trade name and the ingredient,
  both by design in an Arabic-first product.
- **L8.6 Round closure - the deferral list below. Every entry has an owner and a reason.**

## Deferral list

| Item                                                                                                          | Owner                          | Reason                                                                                                     |
| ------------------------------------------------------------------------------------------------------------- | ------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| Control borders at 1.23:1 against a 3:1 bar (`Input`, `Select`, outline `Button`)                             | design-system lane             | shared primitives; page complies once they change                                                          |
| The search field's only focus indicator is a 1px border colour change, with `focus:outline-none` on the input | design-system lane             | shared `SearchField`; a keyboard user cannot see focus on the field                                        |
| Table headings at 700 where the content scale is 400/500/600                                                  | design-system lane             | ruled not this branch's in round 4; page complies when the shared heading weight changes                   |
| `DataTable` exists and no application page uses it; every page hand-rolls a table                             | design-system lane, post-pilot | parent's decision: one page at a time after the first pharmacy is live                                     |
| The unit ("مجم") is dropped by the 390 name cut                                                               | this page, next pass           | needs a wider name column or a two-line name; both cost row height                                         |
| The 390 tree check's zero-size definition                                                                     | this page, fixed in round 6    | kept here only to say it is closed                                                                         |
| Council judgement of every round                                                                              | parent                         | `delegate-skills` is not installed, so judges cannot be dispatched; every round log says "judging pending" |

## The two judgement calls, stated plainly

1. **The 390 column drop keeps the facts.** Stock and price lose their columns at 390 and
   move into the identity cell, so no row hides what a pharmacist came to ask. A drop that
   loses a fact would have been a defect; this one is a layout change and is shown in the
   frame.
2. **The name cut keeps both ends, and prefers the name.** Given a box that cannot hold a
   full product name, the name and the strength number survive and the pack form and unit
   go. The alternative - keep the strength alone - is what produced "… 20 كبسولة".

## Suite at this commit

`cd apps/web && npm test` -> **954 of 958 pass, 112 of 115 files**; the 4 failures are the
base reds carried since round 1 (`pos-cart-scroll-model` x2, `till-z-report.render`,
`home-counters`), none in a file this branch touched. Catalogue package 13 of 13, text
package 18 of 18. Typecheck clean, i18n gate OK, tokens and contrast gates OK, design gate
red only on `pos/page.tsx`'s raw-value budget.
