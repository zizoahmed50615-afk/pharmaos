# A money value carries its currency, and the app decides the precision

A screen does not print a money value as it arrives. It renders it through `formatMoney` (or
`formatAmount` where a column header already states the currency once), and those two functions live
in `apps/web/src/lib/format.ts`.

## The incident

On 2026-12-18 the inventory lane found the same defect on two tabs in one night: a stock value
printed as `198200.12` - no currency, no thousands separator, no precision that matches the rest of
the app - on a screen whose entire subject is what the branch's stock is worth.

Both times `formatMoney` already existed. Both times another tab on the same page already used it.
The tabs written later simply never went through it, and nothing said so. That is the shape of this
defect: not a hard problem, a skipped step, in code written after the convention was established.

## The rule

A text-position interpolation whose expression **is** a money value is a finding:

- a record's field: `<td>{row.total}</td>`
- a field with a numeric method on the end: `<td>{row.total.toFixed(2)}</td>` - the shape that shipped
- a field put through a conversion: `<td>{String(row.amount)}</td>`
- a template holding one: ``<td>{`${row.amount}`}</td>``

The answer is `formatMoney(value, currency)`. The value carries its currency because the cell may be
read on its own - copied into a message, printed on a receipt, read aloud by a screen reader that
never says the column header.

## What does not count, and why each one was decided

- **A prop position.** `value={row.amount}` hands the value to a component. A component that formats
  it is right, and a static check cannot see inside it. Only the text between two tags is a render:
  the check reads the position, not the name. This is the boundary that decides whether the gate is
  usable - read strictly, every well-built presentational component becomes a finding; read loosely,
  the gate is decorative.
- **A bare local.** `{value}` inside `function KpiCard({ label, value })` prints a string its caller
  already formatted. There are ten of these in the tree. They are listed in the inventory and never
  fail, because the check cannot see the caller and a rule that guessed would be wrong every time.
- **The formatter call.** `{formatMoney(row.total, currency)}` is the answer, and so is a ternary
  whose branches both go through it. The exemption matches the exact names, so `myFormatMoney(` is
  not exempt - a lookalike must not quietly become the answer.
- **A count, an id, a rate, a date, a name.** `cash_count`, `sale_id`, `tax_rate`, `price_date`: one
  segment that says "not money" is enough. The name is read a segment at a time rather than by
  substring, because a substring test read `cashier_full_name` as a cash amount and that is how a
  review list stops being trusted.
- **A compound expression.** `{row.total > 0 && <Badge/>}` tests the value rather than printing it.
- **The formatter module.** `apps/web/src/lib/` is where formatting belongs. The defect is
  formatting at a screen.

## The guard

```
node tools/design-rules/check-money-render.mjs                       the rule: exit 1 on any hit
node tools/design-rules/check-money-render.mjs --inventory           the survey, grouped by area
node tools/design-rules/check-money-render.mjs --ratchet FILE        fail only above a recorded count
node tools/design-rules/check-money-render.mjs --write-ratchet FILE  record today's count
node tools/design-rules/check-money-render.mjs --self-test           prove the detector both ways
node tools/design-rules/check-money-render.mjs --only PATH           one file or one directory
```

The detector lives in `tools/design-rules/money.mjs` and is the same one the display-formatting guard
reads. Two gates asking "is this money rendered correctly" from two scans is how two answers start
to disagree, and the disagreement is always found by a person trying to ship.

## The inventory, on the day it was written

28 renders in 7 files. The inventory lane had read the same screens with its eyes and found reports,
returns and purchases; the gate named the same sites from the other direction on the night it was
written, which is the only evidence that a rule describes reality rather than itself.

## The sweep

The screens the inventory lane found are fixed, and the detector was widened in the same pass - it
had been blind to a money value followed by text in the same run, which is exactly the shape of
`{h.total} {h.currency_code}`.

- **reports** - two value columns. The header states the currency through `moneyLabel()`, the cell
  goes through `formatAmount()`, which is what the page's own KPI cards already did.
- **returns** - nine renders across the screen and the printed credit note. On screen the value
  carries its currency (`formatMoney`); on paper the sheet has a currency column, so the number goes
  through `formatAmount` inside its `Ltr` island.
- **purchases** - not a defect. `orderFacts()` formats the money fact at the builder and the four
  renders print a formatted string; the gate flagged them for the field's name. The field is `text`
  now, which costs nothing to keep and needs no exception.
- **customers** - found by the widened detector, not on anyone's list: a purchase history printing
  `{h.total} {h.currency_code}` by hand.

## Where it stands

18 renders in 5 files, and the ratchet may only fall:

```
cashier             2      inventory           3      pos                 6
till-z-report       6      mobile              1
```

The mobile one is a dashboard card printing `String(card.value)` with a hand-written currency label.
It stays because the mobile app has no money formatter to reach for yet - the fix is a formatter in
that app, not a call in that file.

## The requirement on the page, not on the gate

`formatAmount` is exempt because a column that compares figures may state the currency once, in its
header. That exemption is a **requirement on the page**, not a permission from the gate:

> **A cell that renders money through `formatAmount` must have a column header, or a label on the
> card, that states the currency once for that column.**

The gate cannot read that header and does not try. Two checks asking one question is worse than one
check plus a review step that names what it is looking at, so the sentence above is the page's
obligation and the review lane checks it on the frame. The pages that claim the exemption, as of
2026-12-18:

| page    | what it claims                                                                                                             | does it hold                                                                                                                                                                                                                  |
| ------- | -------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| reports | KPI labels carry the currency through `moneyLabel()`, and the value columns state it in the header                         | yes                                                                                                                                                                                                                           |
| returns | on screen the value carries its currency (`formatMoney`); on the printed credit note the sheet has a currency column       | yes, on paper                                                                                                                                                                                                                 |
| cashier | two of three sites state the currency in the same sentence (`${currency}`, and `cashier.short_by` takes it as a parameter) | **no at the third**: the sessions table's discrepancy badge printed `نقص 40.00` under a column headed «الفرق», with no currency in the header or the cell. It now goes through `formatMoney` like the three columns beside it |
| design  | the gallery's specimen card uses `formatAmount` for mock prices                                                            | not a shipped screen; the gallery is a sample of the primitives                                                                                                                                                               |

## What this check cannot see

Whether the currency the formatter was given is the right one, and whether a cell that renders
through `formatAmount` has a column header that actually states the currency. Both are read by a
person looking at the screen; the harness captures are where that happens, and the table above is
where that reading is recorded.
