# Is there an input-VAT column on a purchase line?

**Answer: no.** Not on the order line, not on the receipt line, and not on the supplier ledger. The
only tax column in purchasing is `purchase_orders.tax_amount`, it is header-level, it is written as
zero when the order is created, and nothing reads it.

This settles §18.2 of the launch plan ("is there an input-VAT column on the purchase line?"), which
5.7's scope depended on. Written 29 Dec 2026 against plan-execution at 8729958.

## What the schema actually holds

| Where | Column | What it is |
| --- | --- | --- |
| `purchase_orders` | `tax_amount` (`apps/api/src/pharmaos_api/models/purchasing.py:71`) | Header-level, `server_default 0`. Written as `Decimal("0")` when a purchase order is created (`apps/api/src/pharmaos_api/services/purchase_service.py:312-313`). No code path sets it from a delivery. |
| `purchase_items` | none | The line carries `qty_ordered`, `qty_received`, `unit_cost`, `line_total`, `bonus_quantity`, `discount_amount`, `freight_amount` (`models/purchasing.py:102-130`). There is no `tax_rate` and no `tax_amount`. |
| `purchase_receipts` / `purchase_receipt_lines` | none | The delivery records `delivery_note_ref` and the line's quantities and costs; `grep -n tax models/purchasing.py` returns exactly two hits, both outside these classes (`:40` is the supplier's registration number, `:71` is the order header). |
| `supplier_ledger_entries` | none | Written in raw SQL by `services/supplier_service.py` and `services/pilot_import.py`; the payable is `amount`, with no tax component. |

The code says the same thing twice, in prose:

- `apps/api/src/pharmaos_api/services/purchase_cost_service.py:29-32`: "Per-line tax is not in this
  arithmetic: purchase tax is not modelled on a line yet (`purchase_orders.tax_amount` exists and is
  wired in the VAT milestone), and inventing a term here would make the payable disagree with an
  invoice that carries VAT on its own total."
- `supabase/migrations/20261225000100_*.sql:5`: the line model carries "no bonus or free units, no
  discount, no freight, no per-line tax" — that migration added the first three and left tax out
  deliberately.

## What this means for 5.7

5.7 is not "read the column that is already there". It is new work in three places, and the third is
the one that decides whether the report is right:

1. **Storage.** A per-line rate and amount, on the line the distributor's invoice names them, plus a
   rule for a line received twice at two rates — the same problem `discount_amount` already solved by
   accumulating the amount rather than storing the percent
   (`models/purchasing.py:118-123`).
2. **The payable.** `purchase_cost_service` computes what is owed and what the stock cost as two
   separate figures on purpose ("deriving one from the other would let a rounding decision in the
   price column move the money owed"). Input VAT belongs to the payable — the distributor's invoice
   is the total including it — and must NOT move the batch cost, because the pharmacy reclaims it.
   So `payable` gains a term and `cost per sellable unit` does not.
3. **The report.** 5.7's acceptance line is "the cost report does not build on un-deducted tax". A
   batch priced at a VAT-inclusive cost would overstate COGS and understate margin by the VAT on
   every sale of it. That is the defect the row exists to prevent, and it can only be fixed by
   splitting the two figures at receipt.

## The treatment, decided 29 Dec 2026

Three rules 5.7 has to satisfy, recorded here because the doc is where the next reader looks:

1. **The rate is the profile's, never a literal.** `tax_profiles.vat_rate` for a non-medicine line
   and `medicine_vat_rate` for a medicine one, with NULL meaning exempt - the values confirmed on
   29 Dec. Purchase code reads them; it does not carry its own rate and does not create a second
   place a rate lives.
2. **The cost report SHOWS the input VAT it excluded.** Excluding it from cost is the normal
   Egyptian position, but that is the pharmacy's own tax position and not something the product may
   assume for them: a cost figure that silently drops tax understates cost for anyone who cannot
   reclaim it, and this is the report a pharmacy uses to decide what it can afford to sell at. So
   the excluded amount appears beside the cost, and the total without the exclusion is one figure
   away.
3. **The product records the amount; it does not decide the treatment.** Whether the VAT is
   deductible is the pharmacy's position, taken with their accountant. The device records what the
   distributor charged and what was excluded from cost, and says so in those words on the report.

## What was NOT checked

Whether the supplier's own invoice number and due date are recorded — that is 5.8, and
`purchase_receipts` carries `delivery_note_ref` only.
