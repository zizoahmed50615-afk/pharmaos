# Audit: what the two purchasing specifications ask for, against this tree

First pass, 24 Dec 2026, read at the tip the two documents were landed on. The documents require
this before any implementation, in their own words: they do not establish that any table or
function exists. This is what exists, with the file and line that shows it, and what does not.

**Method, so it can be repeated and corrected:** `git grep` over `supabase/migrations/*.sql` and
`apps/api/src/**/*.py` for each name and its near-synonyms, plus a read of the migration that owns
each table. A term that appears nowhere is reported as absent rather than as "probably covered
elsewhere" - the second is how a gap gets a migration written against a document.

| #   | What the documents need                       | What this tree has                                                                                                                                                                                                                                        | What is missing                                                                                                                                                                             |
| --- | --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Per-item, per-branch historical demand        | `invoice_items` (20260711000500:120) holds every sold line; invoices carry the branch, so demand is **derivable** per item per branch per day                                                                                                             | No stored demand record. Every consumer would recompute it, and two consumers would compute it differently - the documents' own reason for a derived layer with a source and a rule version |
| 2   | Available and projected stock                 | `branch_inventory` (20260711000900:32) is per branch; `medication_batches` (20260711000500:24) carries batch and expiry; `stock_movements` (20260711000500:54) is the movement ledger                                                                     | No projected stock: nothing adds open supply to on-hand                                                                                                                                     |
| 3   | Forecast, safety stock, reorder point         | `branch_inventory.reorder_point` and `min_stock_level` (20260711000900:39, and the comment migration 20261218000800:16-23 explains which governs)                                                                                                         | **No forecast at all** - the word appears in no migration and in no API module. No safety stock. No service level, no confidence figure, no data-limit statement                            |
| 4   | Batch, expiry and open supply                 | Batches and expiry exist (see 2); purchase-order lines and receipts exist (20260711001200, 20261223001900) so open supply is **derivable**                                                                                                                | No view or service that computes open supply per item per branch                                                                                                                            |
| 5   | Supplier offer comparison with effective cost | `suppliers` (20260711001100); `purchase_orders` and lines with `unit_cost` at 4 decimals (20261204000200); `medication_batches.purchase_price` (20260711000500:31, widened by 20261202000100); sale lines snapshot the cost they sold at (20261207000100) | **No supplier offers**: no table of quoted prices per supplier per item, no lead time, no discount or bonus on an offer, so "effective cost" has nothing to be computed from                |
| 6   | Budget allocation                             | Nothing                                                                                                                                                                                                                                                   | **Absent.** No budget table, no allocation, no constraint                                                                                                                                   |
| 7   | Explained recommendations with approval       | Nothing                                                                                                                                                                                                                                                   | **Absent.** There is no recommendation object, no reason, no approval, no permission                                                                                                        |
| 8   | Outcome tracking against the forecast         | Nothing                                                                                                                                                                                                                                                   | **Absent** - and it cannot exist before 3 does                                                                                                                                              |

## What this means for sequencing

Items 6, 7 and 8 have no foundation at all. Items 1, 2, 4 and 5 are **derivable** from tables that
exist, which is the documents' own preferred shape: read the sources, never copy them.

Item 3 is the one that decides whether the forecast half can be built at all. It needs history per
item per branch, and this product has not yet run in a pharmacy: the sales in this tree are tests
and seed data. A forecast fitted to that is a forecast fitted to a fixture. The documents say so
themselves - the engine must work without sales history, with classical rules rather than a learned
model - so the first thing to build is the rule-based half (reorder point, safety stock from lead
time and variance where there is data, open supply, effective cost) and to leave the forecast
behind a named, visible "not enough history" answer rather than a simulation presented as a result.

## Not established by this pass

- Whether a report already aggregates demand per item per branch in SQL (the reports module is
  large and was not read line by line).
- Whether supplier lead times are recorded anywhere outside purchase orders (no column was found,
  but the supplier tables were read by name rather than in full).
- Anything about the desktop or mobile clients.

Each of those is a read, not an inference, and this document should be corrected rather than
extended by guesswork.

## Known limit, recorded rather than carried: the price lives on the order line

`unit_cost` is a column of `purchase_items`, and the goods-in request carries no price of its own
(`ReceiptLineIn`, apps/api/src/pharmaos_api/routers/purchases.py:504), so two deliveries of one order line
at two prices both cost at the line's price. `purchase_receipt_lines` already has a `unit_cost` column of
its own (20261226000100), so what is missing is a field on the request and the rule for which price wins
when the delivery's price and the line's disagree - the receipt's, with the line's kept as the approved
price it was ordered at. It becomes real the day a pharmacy buys the same item from two distributors at
different prices inside one order, or a distributor changes its price mid-order; for one pharmacy and one
distributor the line's price is the approved price and the arithmetic inside a delivery is exact.
