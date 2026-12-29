# Catalogue round 7 - L7: consistency with the design system

Production captures for the page (`next build` + `next start -p 3100`, build id
`7ZPreO5Mcb1L9lUrowu9K`). The `/design` specimen is **not routable in a production
build** by its own decision (`design/layout.tsx`: `if (process.env.NODE_ENV === 'production')
notFound()`), so the parity measurements were taken on a dev server on port 3101 and are
labelled dev throughout; every page frame in this round is production. Independent review:
unverified. Verdict: judging pending.

## L0 - capture set and instruments

| Frame / dump           | Path                                   | Mode            |
| ---------------------- | -------------------------------------- | --------------- |
| 390 page, after        | `/downloads/r7/w390-final.png` + pack  | production      |
| 1440 page, after       | `/downloads/r7/w1440-final.png` + pack | production      |
| 390 page, sort control | `/downloads/r7/w390-sort.png` + pack   | production      |
| specimen, 1440         | `/downloads/r7-dev/design.png` + pack  | dev (port 3101) |
| page, 1440             | `/downloads/r7-dev/catalog.png` + pack | dev (port 3101) |

**Guard lesson, recorded because it bit me in this round.** Measuring the specimen, I
weakened the capture guard for it (`headingIncludes: ""`, `minRows: 0`) and the guard passed
on a **404 page** - the specimen's own production behaviour. The h1 in the output said
`["404"]`, which is how it was caught. The guard now refuses an empty heading expectation:
a frame must name the page it should be, or it is not written.

## L7.1 Reuse - the page's controls and where they come from

| Control                                                     | Primitive                                                                                                                                                                                                                                                                                                |
| ----------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| row action, pager, add, import, export trigger, sort toggle | `Button` (`packages/ui`)                                                                                                                                                                                                                                                                                 |
| branch selectors (1440 and 390)                             | `Select`                                                                                                                                                                                                                                                                                                 |
| search field                                                | `SearchField` (its inner `input` is the primitive's, radius 0 because the container carries the frame)                                                                                                                                                                                                   |
| prescription / controlled / out-of-stock badges             | `Badge`                                                                                                                                                                                                                                                                                                  |
| panels                                                      | `Card` / `CardContent`                                                                                                                                                                                                                                                                                   |
| carets, search glyph                                        | `Icon`                                                                                                                                                                                                                                                                                                   |
| sortable column headings                                    | hand-rolled `<button>` inside `<th>` - deliberate: it is a table-heading control, `aria-sort` lives on the `<th>`, and the table-shape gate reads the page's own JSX                                                                                                                                     |
| the table itself                                            | hand-rolled `<table>` - **as is every page in the app**: `DataTable` exists in `packages/ui` and no application page uses it (only the specimen). Adopting it here alone would make this page the only one that differs. Reported to the design lane as a system decision, not changed from this branch. |

## L7.2 Tokens

- `npm run check:tokens` -> class-token gate OK: 394 tokens used, 822 selectors in the
  compiled stylesheet, 0 unresolved, 0 on the ratchet.
- `npm run check:contrast` -> 13 declared pairs, 26 checked across both themes; 101
  background/foreground pairs emitted, 20 distinct on theme tokens, 40 measurements across
  both themes, 0 below 4.5:1, 7 token pairs not in the declared list, 0 on palette colours.
- `npm run check:design` -> **fails on a raw-value budget that is not this page's**:
  23 measured in 13 files against a budget of 22, and the only named file is
  `apps/web/src/app/(app)/pos/page.tsx` with 8 raw values against 7. This branch never
  touched that file; it is a pre-existing red carried by the POS lane. The catalogue's own
  files are inside budget.

## L7.3 Same component, same look - measured, and four deltas fixed

Measured by fingerprinting every visible `button`, `select` and `input` in `main` on the
specimen and on the page: tag, height, padding, radius, font size, weight. The specimen's
own controls are `44|0/16|10px|14px|600` (default Button), `36|0/12|10px|14px|600` (Button
sm), `44|0/12|10px|14px|400` (Input/Select).

Deltas found on the page and fixed in this round:

1. Branch selects at 36px (`h-9` override) where the `Select` primitive has no such variant
   and renders 44. Now 44 at both widths.
2. The export popover's `<summary>` at 36px with `rounded-md` written as a raw class. Now
   `h-[var(--control-h-md)]` and `rounded-[var(--radius-md)]`.
3. The sortable heading button at `rounded-sm` (6px) where every control on the page is
   10px. Now `rounded-[var(--radius-md)]`.
4. The new 390 sort control: the select carried `text-xs` (12px) against the primitive's
   14px, and the direction toggle was 36px. Now both 44 with the primitive's type.

After: 1440 - 19x `button|36|0/12|10|14|600` (Button sm, as on the specimen), 2x
`select|44|0/12|10|14|400` (as on the specimen), 2x `button|44|0/16|10|14|600` (default
Button, as on the specimen), 4x `button|44|0/0|10|12|400` (the sortable headings), 1x the
search field's inner input. 390 - 18x `button|44` (row actions), 2x `select|44`, 2x
`button|36` (the pager), plus the sort control's select and toggle at 44. Table header row
61px and document overflow 0 at both widths, unchanged from round 6.

Recorded and not changed: the pager stays 36px at 390. It meets L5.4's alternative bar
(24x24 with 8px of separation) and it is the Button primitive's own `sm` size, so the
"delta" is the system's size, not a hand-tuned value.

## The defect round 6's instrument found, fixed here

At 390 the table renders the name column and the action column; the company, stock and price
heading cells are `display: none`, so their sort buttons were 0x0 and unreachable, and the
page had no other sort control. A labelled `Select` plus a direction toggle now carries the
same four keys and the direction below `sm`, disabled during a search for the same reason
the headings are. Measured after: the select is 290x44 with options
`name|manufacturer|on_hand|selling_price`, the toggle is 44x44, both with accessible names.
Test: `catalog.the-three-heading-only-keys-have-a-control-on-a-phone` - it asserts the four
option values, that choosing one requests `sort=selling_price&direction=asc`, and that the
list restarts from the first page.

## The test-isolation defect found while writing that test

The empty-result test replaced the module mock's implementation and never restored it, so
every later mount in that file rendered the empty state; the new test failed with "the table
never rendered" until the mock was restored. Fixed with an explicit `restoreList()` in that
test, with the reason written next to it.

## Suite at this commit

`cd apps/web && npm test` -> **951 of 955 pass, 112 of 115 files**. The 4 failures are the
same base reds carried since round 1, none in a file this branch touched:
`pos-cart-scroll-model` x2, `till-z-report.render`, `home-counters`. Catalogue package:
13 of 13. Typecheck clean, i18n gate OK (2654 keys in both dictionaries), tokens and
contrast gates OK, design gate red only on the POS file named above.
