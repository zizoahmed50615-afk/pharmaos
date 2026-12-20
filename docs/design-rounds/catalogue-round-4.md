# Catalogue, design review round 4: spacing, borders, padding, typography (L4)

Status: **OPEN, verdict judging pending.** Four checks measured, one fail deferred to
the design system with a reason, three owed.

Branch `page/catalogue`, commit `f08059b9`.

## L0. Evidence precondition

- **L0.1** 1440x1000, real shell, commit `f08059b9`. 390 measured where stated.
- **L0.2** `/catalog`, light, populated list (17 rows), one branch.
- **L0.3** The harness pack carries computed style for 406 elements at 1440 and 213 at
  390, which is what this lens needs: padding, margin, border, radius, shadow, font
  size and weight per element.
- **L0.4** S3 populated captured; the spacing and type checks do not depend on a state
  the round did not reach, except L4.5 (wrapping), which needs the long-name state and
  is owed.
- **L0.5** Reviewer: the builder. **Independent review unverified.**

## Round 4's subject: L4

| check                                  | result                                  | measurement                                                                                                                                                                                                                                                                                                                                                             |
| -------------------------------------- | --------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L4.1 spacing from the scale            | **pass**                                | Every non-zero padding value on the page is a multiple of 2px and belongs to the 4px scale with its half-steps: 2, 4, 6, 8, 10, 12, 16, 24 (counts 14, 2, 24, 85, 14, 179, 6, 8). The only negative margins are the ten `-1px` used by the badge's ring and one `-4.5px`, both of which are optical corrections rather than layout.                                     |
| L4.2 radius from the scale, concentric | **partly measured**                     | Five radii in use: 0 (216 elements), 6px (12), 8px (1), 10px (17), 14px (1 card) and `rounded-full` (8, reported by the browser as 3.35544e+07px). That is the system's scale rather than ad-hoc values. Concentric nesting (inner radius not larger than outer minus the gap) is **unverified**: it needs each nested pair's gap measured, which this pass did not do. |
| L4.3 optical alignment                 | **unverified**                          | Needs ink-box-to-container measurement per card; L3.3 measured ink inside the _line_ box, not inside the card's padding box.                                                                                                                                                                                                                                            |
| L4.4 bounded type scale                | **fail, deferred to the design system** | Font sizes are inside the bound: 11, 12, 14, 16, 24 on the page (plus the shell wordmark's 68px), five distinct against a limit of seven. **Weights are not: four distinct on the page** - 400 body, 500 badges and the export link, 600 identity names and buttons, 700 table headings and the title - against a limit of three.                                       |
| L4.5 wrapping quality                  | **unverified**                          | Needs the long-name state measured for characters per line and last-line orphans; the clipped-name work in round 1 removed the wrapping case from the identity column, but the maker column still wraps and was not measured.                                                                                                                                           |
| L4.6 nothing touches an edge           | **unverified**                          | Needs the minimum ink-to-edge distance per block, which is the same measurement L4.3 is missing.                                                                                                                                                                                                                                                                        |
| L4.7 border discipline                 | **pass**                                | One border width across the page (0px on 238 elements, 1px on 17) and the dividers and the card share the same colour family.                                                                                                                                                                                                                                           |
| L4.8 shadow discipline                 | **pass**                                | Two distinct shadows: `shadow-sm` on ten elements and a larger one on two, with 241 elements carrying none. An overlay's shadow is not on this screen because no overlay was captured this round.                                                                                                                                                                       |

## Problems found

### 1. Four weights against a limit of three (deferred, with a reason)

Measured per element from the harness pack: 400 on 174 text elements, 500 on 10 (the
two badges «يتطلب وصفة» and «مادة خاضعة للرقابة», the export link and the branch
label), 600 on 59 (the identity names and the buttons), 700 on 11 (the table headings
and the page title). Four distinct weights on one screen against the lens's bound of
three.

**Deferred with a reason, an owner and a date.** Owner: the design-system lane. Date:
this week. Why it is not fixed here: both candidate fixes live in shared primitives -
either the `Badge` primitive's 500 becomes 600 (matching the identity weight, which is
where a badge's weight belongs), or the table headings' 700 becomes 600 and the
hierarchy leans on size and colour. Changing `Badge`'s weight in one page's classes
would leave the catalogue's badges looking different from every other screen's, which
is a worse defect than the one it fixes and is exactly the class the design-system
lane exists to prevent. The recommendation, for that lane: badges 500 -> 600, because
it removes a weight without flattening the title.

## What is still owed before this round can close

1. L4.2's concentric nesting, L4.3 and L4.6's ink-to-edge measurements, and L4.5's
   wrapping quality in the maker column.
2. The design-system decision on the fourth weight.
3. The verdict: judging pending.
