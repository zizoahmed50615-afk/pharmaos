# A value is formatted for what it is, not at the call site

Written 2026-12-18, after the same number printed two ways on two screens in the same minute.

## The incidents

- **Five sites printed a raw ISO date to a screen.** `2026-12-18T00:00:00Z` is a transport format that
  reached the reader because the screen printed what the API sent.
- **A shortage quantity printed `10.000` on one screen and `300` on the screen beside it.** Same unit,
  same day, two renderings, because one screen formatted and the other printed the decimal string the
  column type produced.
- **`mm/dd/yyyy` appeared inside an Arabic screen** out of a browser-native input, in the one place
  nobody had looked.
- **Two money formatters disagreed by one piaster** on an exact half: `toFixed` rounds half away from
  zero and Python's `Decimal.quantize` rounds half to even, so the screen quoted 12.35 for a refund the
  server computed as 12.34.

Every one of them is the same defect: the formatting decision was made at the call site instead of in
the module that owns it, so two screens showing the same value could not be made to agree by fixing
either one.

## The rule

`apps/web/src/lib/format.ts` owns display formatting: `formatDate`, `formatDateTime`, `formatMoney`,
`formatAmount`, `formatCount`, `formatPercent`, `formatQty`, `formatDeduction`, `formatMoneyHalfEven`.
A screen calls one of those. A screen that calls `Intl`, `toFixed` or `toLocale*` has opened a second
formatter, and the second formatter is the one that will be wrong on the screen nobody is looking at.

**Money carries its currency.** A money value on a screen is `formatMoney(amount, currency)`. A bare
number in a column is acceptable only where the column header states the currency once, and that
decision belongs to the column, not to the cell.

## What counts, in shipped screens and components

- **date**: `toISOString`, `toLocaleDateString`, `toLocaleTimeString`, `toLocaleString`,
  `new Intl.DateTimeFormat`
- **number**: `toFixed`, `new Intl.NumberFormat`
- **percent**: a `%` glued to a rendered expression, `{percent}%` or `` `${x}%` ``, because the number
  beside a unit is the number a reader compares down a column and it has to be formatted like the rest
  of the column
- **raw date**: a date-shaped value interpolated into JSX with no formatter, `{row.expiry_date}`

## What does not count, and why each one was decided

- **The formatter module, and the rest of `lib`.** That is where a formatter belongs. The defect is
  formatting at a screen, and a value in `lib` that never reaches a screen cannot be one. These are
  counted in the inventory and never fail the run.
- **The machine key.** `toISOString().slice(0, 10)` is the `yyyy-mm-dd` day that an `<input type="date">`
  and a query parameter both take. It is a machine value, not a display value.
- **A conversion on the way to the formatter.** `formatMoney(Math.abs(x).toFixed(2), currency)` and
  `formatDateTime(new Date().toISOString())` both format through the one module; the inner call is not a
  second formatter. The check walks back to the enclosing call and skips it.
- **A milli-unit helper.** `apps/web/src/app/(app)/pos/stock-issues.ts` rounds to thousandths for stock
  arithmetic; the result is an integer count, never shown. Named with that reason rather than left to
  an inline comment.
- **A test.** A fixture asserts on a formatted string; it does not render a screen.

## The money convention, and the list that reviews it

Two shapes, and the shape decides where the currency lives:

- **A money cell in a table takes its currency from the column header, stated once.** A column headed
  with the currency carries the unit for every cell under it. Repeating it in each cell is noise, and the
  header is the one place it can be read once and applied to the comparison the column exists for.
- **A money value anywhere else carries its currency with it.** A total on a card, a line in a drawer, a
  figure in a sentence: there is no header to borrow from, and a number without its unit is a question.

That is what the two functions are for. `formatAmount` is the table cell whose header states the
currency; `formatMoney` is everywhere else.

**Money is enforced by its own gate now, and this check no longer lists it.** This document argued for
weeks that a bare money cell might be right if its column header stated the currency once, and that a
static check could not read a header's intent. The argument was reasonable and it cost two tabs in one
night: a stock value printed as `198200.12`, on a screen whose subject is what the stock is worth, while
`formatMoney` sat in the module and another tab already used it. So the header question is a review step
and the render is a gate: `tools/design-rules/check-money-render.mjs`, rule in
`packages/ui/src/money-render.md`, detector shared with this check in `tools/design-rules/money.mjs` so
the two cannot disagree about what money is.

The convention above still stands - `formatAmount` for a cell under a currency header, `formatMoney`
everywhere else - and the gate is what makes a cell that uses neither visible.

## The guard

```
node tools/design-rules/check-display-formatting.mjs                # the rule: fails on any hit
node tools/design-rules/check-display-formatting.mjs --inventory    # the survey, grouped by area
node tools/design-rules/check-display-formatting.mjs --self-test    # prove the detector, both directions
npm run check:format                                               # what the release gate runs
```

`npm run check:format` is the ratcheted form, `--ratchet tools/design-rules/display-formatting.ratchet.json`,
and it is in the runner (`apps/web/scripts/gate.mjs`). It fails on an addition, not on a total. The
ratchet may only fall.

## The inventory, on the day it was written

37 hits in 13 files, none of them fixed, plus 30 bare money renders listed:

- **19 number** (`toFixed`, `Intl.NumberFormat`): inventory (11), system-health (5), pos (4), cashier
  (3), purchases, and the three components that build a size or a percentage themselves.
- **8 percent**: inventory (2), system-health (3), strip-controls (2), discount-approval-modal (1).
- **6 raw dates**: inventory (2), prescriptions (2), pos (1), reports (1). These are the ISO dates on
  screen that the incident named.
- **4 date**: devices (2), settings (2), each printing a timestamp through `toLocale*`.

The full list, with the exact line and literal, is `--inventory`.

## Where it stands

Fixed the same night: system-health (four pairs and five formats), cashier (three amounts), devices
(two timestamps), settings (the printed sheet and the licence date), reports (the expiry column),
purchases (the quantity helper), the design gallery's sample prices, and the shell's zoom percentage.
The ratchet stands at 20, all of it in files another lane held that night: inventory, pos,
prescriptions, catalog-import-modal and the discount approval modal.

## What this check cannot see

Whether the formatter is the right one for the value. `formatQty` clamps at zero, which is correct for
availability and a lie for a ledger figure of -1; that was the second shared helper in one night to be
right in one place and wrong in another. A shared formatter is named for what it decides, and the check
cannot tell which decision a call site needed.
