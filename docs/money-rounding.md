# Money rounding rule

Every amount in PharmaOS is a whole number of piastres (EGP 0.01). Egypt has no
unit below the piastre, so nothing is ever stored, printed or sent to the ETA
with a third decimal.

The one rule: **half-up to the piastre.** `5.025` becomes `5.03`, `5.024`
becomes `5.02`, `-5.025` becomes `-5.03` (magnitude rounded, sign kept). Half-up
is what a cashier, an accountant and the printed receipt all expect. Banker's
rounding (half-even) is deliberately not used, and no code path may rely on the
interpreter default: Python's `Decimal.quantize` defaults to half-even, so every
money `quantize` names `rounding=ROUND_HALF_UP` explicitly. `pharmaos_api.money`
is the implementation; this document is the rule it implements.

## Where it applies

- Line total: `quantity x unit_price`, rounded half-up to the piastre.
- VAT extraction from a VAT-inclusive gross: `vat = gross x rate / (100 + rate)`,
  rounded half-up to the piastre, `net = gross - vat`. Egyptian retail prices are
  inclusive, so the shelf price is the gross and VAT comes out of it.
- Discounts: a percentage discount is computed on the gross and rounded half-up;
  an invoice-level discount is pushed onto the lines pro rata and the last line
  absorbs the remainder, so the shares add to exactly the discount.
- Invoice totals: subtotal, tax and total are each a sum of already-rounded line
  figures. Totals are never re-derived from unrounded intermediates.
- Refunds and credit notes: same rule, computed from the stored line figures of
  the original invoice, never by re-pricing.

## Fractional quantity

A quantity may carry three decimals (a third of a pack, 1.5 tablets). The
product is rounded once, at the line total, half-up:

| quantity | unit price | exact | charged |
| -------- | ---------- | ----- | ------- |
| 1.5      | 3.35       | 5.025 | 5.03    |
| 0.5      | 3.35       | 1.675 | 1.68    |
| 1.5      | 3.45       | 5.175 | 5.18    |

Half-even would charge 5.02 and 5.18 for the first and third rows: same cart,
different total, and a discrepancy that only shows up in the VAT return.

## Percentage discount

`amount = gross x percent / 100`, rounded half-up. On a half-piastre gross the
rounding is visible: 10% of 5.05 is 0.505, which is charged as 0.51. The
discounted line total is then the rounded discount subtracted from the gross, and
VAT is re-extracted from the smaller total at the same rate (a discount reduces
the taxable base).

## Per line versus on the total

VAT is computed **per line** and summed; the invoice's tax figure is the sum of
the line figures. That is the rule, and it means an invoice's VAT can differ by a
piastre from extracting VAT from the invoice total in one shot:

- Two lines of 0.35 at 14%: each line's VAT is 0.0430 -> 0.04, so the invoice
  carries 0.08.
- Extracting from the 0.70 total in one shot gives 0.0860 -> 0.09.

The per-line figure is what is stored, printed and reported, because the ETA
receipt lists lines and each line's tax must add up to the invoice's tax. Any
comparison against a single-shot calculation must expect a difference of up to
one piastre per line.

## Prices a human enters

A price a person types must be a whole number of piastres; a sub-piastre price is
refused at input with a validation error (see `money.require_whole_piastre`). The
price columns are `NUMERIC(12,2)`, so a sub-piastre price would otherwise be
rounded silently on insert and every sale, valuation and report would rest on a
price nobody entered. The refusal names what to do instead: price the smallest
unit actually sold, or round the pack price so dividing it gives whole piastres.

Two things are not prices and keep their own precision: a quantity (three
decimals) and a per-smallest-unit cost (four decimals, derived by dividing a pack
cost).

## Enforcement

Until 2026-12-19 nothing failed when a code path ignored this rule, and 45 sites relied on the
interpreter default: 25 that quantize to a literal scale, and 20 helpers that take their exponent
from their caller. `apps/api/scripts/check-money-rounding.py` is the gate now - it parses every
`quantize` in `apps/api/src`, fails when a money (0.01) or quantity (0.001) exponent does not name
its rounding mode, and **fails loudly when the exponent is not a literal at all**, because a helper
that quantizes to whatever it is handed is invisible to a pattern that only matches constants. That
blindness is how `receipt_price_service._q` rounded every price in its file through the default
without any check noticing.

**None of the 45 changes a number on today's paths.** Every price is pinned to two decimals at the
boundary (`decimal_places=2` on the routers) and read back from a `NUMERIC(12,2)` column, so
quantizing it at 0.01 is exact; the quantities are exact at the three-decimal scale they are rounded
to. The enforcement is there so that a future change to either boundary cannot silently produce a
wrong piastre - which is exactly how the oversold variance reader went wrong when its arithmetic
moved from SQL into Python.

One argument changed with it: `eta_adapter.py` now rounds its expected VAT half-up, which is what
`_vat_split` already did, so the 0.01 comparison tolerance between them no longer carries a
rounding disagreement. That comparison was a rule kept by a tolerance; it is now kept by the rule.

## What this rule does not settle

- Rounding of quantities: three decimals, half-up, independent of this rule.
- Whether the ETA's own e-invoice schema has a stricter rounding requirement than
  half-up-to-the-piastre. The repository documents none, the code has always
  behaved this way, and the ETA adapter is still a simulator, so this needs
  confirming against the published ETA SDK before the first real submission.

## How the rule is enforced, and how the enforcement is proven

`apps/api/scripts/check-money-rounding.py` fails when a `quantize` on a money or quantity exponent
names no rounding mode, and it fails when the exponent is not a literal at all, because then it
cannot see what is being rounded.

Proven by planting a sixth: an unpinned `quantize(PIASTRE)` was added to
`services/packaging_levels.py` on 24 Dec 2026 and the check answered

    FAIL: 1 money rounding(s) rely on the interpreter default
      src/pharmaos_api/services/packaging_levels.py:375: value.quantize(PIASTRE)  [exponent is not a literal: this check cannot see what it rounds]

exit 1. Removed, and the same command answered `OK: 278 files, every money quantize names its
rounding mode`, exit 0.

**This record is temporary, and its permanent home is pending.** It belongs in
`tools/design-rules/plant-audit.json` beside the other plants. That file is cross-checked against
the npm script list by `check-gate-manifest`, and this gate is a python script in
`apps/api/scripts` wired through `gate-api.sh` rather than an npm script, so the entry is added in
the batch that runs that check. Until then this paragraph is the only record of the plant, and a
plant recorded in a file nothing checks is weaker than one in the file that does.

The five it found on the first run are pinned: the pack price rounds
`ROUND_HALF_UP` like every other money value, and the allocation rounds `ROUND_FLOOR` so unit prices
can never add up to more than the pack price.
