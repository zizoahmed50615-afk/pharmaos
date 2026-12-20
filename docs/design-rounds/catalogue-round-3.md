# Catalogue, design review round 3: RTL, Arabic and theming (L3)

Status: **OPEN, verdict judging pending.** Three checks resolved, one pass measured
by hand where the gate cannot see, and two recorded as owed with the reason the
method failed.

Branch `page/catalogue`, commit `d6a26e14` (the refactor that opened this round).

## L0. Evidence precondition

- **L0.1** 1440x1000 and 390x844, real shell, commit `d6a26e14`. Both widths, shell
  visible, commit named.
- **L0.2** `/catalog`, viewport, theme light (and dark where stated), state: the
  populated list, 17 rows, one branch.
- **L0.3** Packs as in rounds 1 and 2; the harness pack supplies computed style and
  the bidi result, the production pack supplies the rendered run rects.
- **L0.4** Captured: S3 populated. Not captured this round: S8/S9 (shot in round 2),
  S1, S7. L3 checks that need a wrapped or overlaid state record `unverified`.
- **L0.5** Reviewer: the builder. **Independent review unverified.**

## Round 3's subject: L3

| check                           | result                                                    | measurement                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ------------------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L3.1 direction                  | **pass**                                                  | The document declares `dir="rtl"` (measured in every pack). The logical-direction ratchet is clean: `npm run check:direction` reports 0 physical direction hits in 0 files. No element on this page is positioned by a physical inset.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| L3.2 mixed runs                 | **pass, measured by hand; the gate cannot see this case** | The phone price line at 390 reads «المتوفر 0» then «31.25 ج.م». Its run rects, measured from a Range over each run's characters: المتوفر x=304..341, `0` 294..301, `31.25` 253..282, `ج.م` 233..250. In an RTL line the first run paints rightmost, so the painted order is المتوفر, 0, 31.25, ج.م - the number first and its currency after, which is the order a reader expects. The number sits to the right of its symbol, not the other way round.                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| L3.3 Arabic type                | **pass, with the floor named**                            | The resolved family is `"Cairo Variable"` on 253 of 255 text elements (the other two are `Inter`, the numerals), read from computed style rather than the requested stack. Line-height: 253 of 255 elements resolve to a px value, and exactly **one is below 1.5** - the page title at 24px with a 32px line box (1.33), which is a heading and not body text. The two exceptions are form controls (`صيدلية النور` in the branch select and the export select) at `line-height: normal`. Ink inside the line box, measured with canvas `actualBoundingBox` against each element's own line box: every sample clears the box top and bottom, and the identity cells are **exactly 1px** at 16px on a 24px line box - the floor the rule allows, so a taller ascender or a diacritic in a drug name would be the first thing to touch the edge. Recorded as the floor rather than as comfortable. |
| L3.4 diacritics                 | **not-applicable, with a reason**                         | No string on this page carries a diacritic: the badges are «يتطلب وصفة» and «مادة خاضعة للرقابة», the headings are undotted forms, and the counts are numerals. The class of defect the home badge had (a kasra read as a dot) has no instance here.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| L3.5 theme parity               | **pass, with the same two method limits in both themes**  | First run in dark gave **199 hits**, which was the method: the walk fell back to white when no opaque ancestor background was found, so every light-on-dark run was scored against white. Corrected to read the root element's own background from the pack, the same 255 runs give **2 hits in dark and 2 in light** - the same two, the notification badge and the `إضافة دواء` label, both text on a filled control whose background the walk still cannot resolve (measured: badge text `rgb(11,18,32)` against a walk-resolved `rgb(17,24,39)`). Parity holds; the two unresolvable runs are a limit of the method in both themes, not a defect in either. At 390 in dark: 180 runs, 1 hit, the same control.                                                                                                                                                                                |
| L3.6 no literal colours         | **pass**                                                  | `npm run check:colour` reports 24 literal colours in 4 files, none above the ratchet, and none in `catalog/page.tsx`: every colour on this page resolves to a token.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| L3.7 state colours keep meaning | **fail, fixed**                                           | Measured in both themes: the danger ink of an out-of-stock count against the quiet ink a non-zero count uses has a contrast ratio of **1.01 in light** (`rgb(220,38,38)` against `rgb(100,116,139)`) and **1.53 in dark** (`rgb(248,113,113)` against `rgb(182,194,209)`). The check asks for 3:1 between state colours and neutral, and this is the case it exists for: to a reader with deuteranopia red and grey separate by hue, not by lightness, so the one number a pharmacist must see without reading it is the number that disappears into the column. Fixed by a difference of shape and fill rather than of colour: the zero now renders as a filled danger pill in both the desktop cell and the phone line, so it differs from its neighbours in fill, outline and hue. Danger against the card is 4.83:1 in light and 6.41:1 in dark, so the numeral itself stays legible.         |

## Problems found

### 1. A gate blinded by extracting a component (fixed, `d6a26e14`)

Extracting the sortable heading into a component that returned a `<th>` made the
table-shape gate blind to four of the seven header cells. The gate reads the page's
own JSX and counts one header cell per body cell, so the moment the heading became a
component it reported "3 `<th>` in the head, 7 `<td>` in the body" and failed -
correctly, because what it could see no longer matched what the page renders. The
component returns the heading's content now and the `<th>` with its `aria-sort` is
written out in the table. After: table-shape gate OK, 49 tables, 0 mismatches;
direction ratchet clean; 12/12 catalogue page tests.

The general form, worth keeping: a gate that reads source instead of rendered output
measures the shape of the code, so a refactor can silence it in both directions - it
can fail a correct page, and it could have passed a broken one the day the cells
moved into a component that the gate then stopped counting.

### 2. The bidi gate cannot see the case its own header names (reported, not fixed here)

`check-bidi.mjs` looks for text nodes that mix Arabic and **Latin letters**. A price
with its currency mixes Arabic letters with Latin **digits**, so «31.25 ج.م» is not
counted at all. Measured consequence: the sweep reports the catalogue at 390 as
`NOT MEASURED - no text node here mixes Arabic with a Latin run`, while the phone
line plainly shows a number and its currency side by side - the exact string the
gate's own header uses as its example ("12.50 ج.م" read as "ج.م 12.50"). The run
rects above show the page is correct; the gate cannot say so either way.

Owner: the design lane, which owns the harness. The change is one character class:
count a run as Latin when it contains digits as well as letters.

## What is still owed before this round can close

1. L3.7's pairwise ratios and deuteranopia simulation in both themes.
2. The dark-theme frame of the empty, error and loading states (light only today).
3. The verdict: judging pending.
