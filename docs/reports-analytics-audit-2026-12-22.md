# Reports & Business Intelligence — audit before the build

Phase 6 of the specification he sent on 2026-12-22, section 9. This document answers, for every
report that exists in the product today: what it computes, which tables it reads, whether it
reconciles with the operations behind it, and what it would take to drill from a figure into the
rows that compose it.

Base: `zizoahmed50615-afk/pharmaos`, branch `integration`, commit `9dacd0a`. The repository named in
the specification (`mi9092921-alt/pharmaos`, `feat/design`) is the old one the project was rescued
from; nothing here refers to it. Line numbers are from the base commit.

## 1. What exists today

| # | Surface | Route | Code | Reads | Day key | Gate | Export | Drill from a figure |
|---|---------|-------|------|-------|---------|------|--------|---------------------|
| 1 | Sales report | `GET /api/v1/reports/sales` (`routers/reports.py:199`) | `reporting_service.sales_report:130` | `invoices`, `invoice_items`, `returns`, `medications` | `created_at` (local cast) | `reports.sales` | CSV (`:220` → `sales_report_csv:669`) | none |
| 2 | Profit & loss | `GET /reports/profit-loss` (`:243`) | `profit_loss_report:322` | `invoices`, `invoice_items`, `returns`, `return_items`, `expenses`, `expense_categories`, `categories`, `medications` | `created_at`; expenses by `expense_date` | financial (`reports.financial`) | CSV (`:264` → `profit_loss_csv:636`) | none |
| 3 | Supplier performance | `GET /reports/suppliers/performance` (`:384`) | `supplier_performance_report:719` | `purchase_orders`, `purchase_items`, `suppliers`, `stock_movements` | `order_date` | financial | CSV (`:399` → `:864`) | none |
| 4 | Customer analytics | `GET /reports/customers/analytics` (`:419`) | `customer_analytics_report:919` | `invoices`, `returns`, `customers`, `data_subjects` | `created_at` | `reports.sales` | CSV (`:440` → `:1046`) | to the customer file only (`customers.py:391` → `customer_service.customer_history:674`) |
| 5 | Stock level | `GET /reports/inventory/stock-level` (`:685`) | `inventory_service.stock_level_report:2724` | `branch_inventory`, `medications`, `medication_packaging` | as of now | `reports.inventory` | CSV (`:706` → `:2793`) | none |
| 6 | Inventory valuation | `GET /reports/inventory/valuation` (`:724`) | `inventory_valuation_report:2842` | `medication_batches` | as of now | financial | none | none |
| 7 | Oversell variance | `GET /reports/inventory/oversell` (`:891`) + lines (`:850`) | `oversell_report:2904`, `oversell_variance_lines:3015` | `oversell_variances`, `invoices`, `users` | `created_at` | `reports.inventory` | none | lines list exists (a table of the variances), but not opened from the summary figure |
| 8 | Movement | `GET /reports/inventory/movement` (`:910`) | `movement_report:3185` | `stock_movements`, `medications`, `branch_inventory` | `created_at` | `reports.inventory` | none | none |
| 9 | Expiry & waste | `GET /reports/inventory/expiry-waste` (`:929`) | `expiry_waste_report:3300` (+ `expiry_alerts:2463`, `batch_status_report:2582`) | `medication_batches`, `stock_movements` | as of today + `created_at` for waste swept | `reports.inventory` | none | batch rows inside the buckets, no drill from a total |
| 10 | Tax inspection bundle | `GET /reports/tax-inspection-bundle` (`:950`) | `tax_bundle_service` | many | range | `reports.export` | ZIP | n/a |
| 11 | Z-report (the till) | `GET /api/v1/z-report` (`routers/cashier.py:555`) | `cashier_service.day_report:850` | `invoices`, `payments`, `returns`, `customer_ledger_entries`, `expenses`, `cash_movements` | `business_day` | `cashier.session` tier | none | none |
| 12 | Session report | `GET /sessions/{id}/report` (`:532`) | `session_summary:389` | `payments`, `cash_movements`, `expenses` | session | `cashier.session` | none | none |
| 13 | Debtors | `GET /api/v1/receivables/debtors` (`routers/receivables.py:74`) | `receivables_service.debtors:478` | `customers`, `data_subjects`, `customer_ledger_entries`, `customer_branches` | none (current balance) | `receivables.*` | none | to the customer ledger (`:181` → `statement:423`) |
| 14 | Customer history | `GET /api/v1/customers/{id}/history` (`routers/customers.py:391`) | `customer_service.customer_history:674` | `invoices`, `invoice_items`, `returns`, `customer_ledger_entries` | `created_at` | `customers.read` | none | it IS the drill, one customer deep |
| 15 | Audit log | `GET /api/v1/audit` | `audit_query_service.list_entries:303` | `audit_logs` | `created_at` | `audit.read` | CSV | the operations' own trail |

The web screen is one page with five tabs: sales (`reports/page.tsx:413`), inventory (`:1480`),
profit (`:803`), suppliers (`:1102`), customers (`:1298`). Every figure on it is text. The only
outbound links are the five CSV export links (`:471`, `:857`, `:1140`, `:1336`, `:1537`).

## 2. What does not reconcile — defects found, in the order they were fixed

Two of these are the same class of defect the specification is about: a number that is internally
consistent and disagrees with the operations behind it.

### D1 — A split-tender sale was filed under one "mixed" bucket

`sales_report` grouped `invoices` by `invoices.payment_method` (`reporting_service.py:170-186` at
base). A sale paid 10.00 cash + 20.00 card stores `payment_method = 'mixed'` on the invoice and its
real methods on its `payments` rows (`sales_service.py:1314`). So the report's cash figure was
0.00 for a sale that took 10.00 into the drawer, and a 30.00 "mixed" row that no drawer can hold.

The Z-report already had the right rule (`cashier_service.py:862-880`): single-method invoices from
the invoice, split ones from their tender lines. The report did not.

Proof, before the fix: `test_a_split_tender_sale_puts_only_its_cash_line_in_the_cash_figure` —
till cash `10.00`, report cash `0.00`. After: both `10.00`, and the gross is `30.00` on both sides.

### D2 — The reports' day was `created_at`; the till's day is `business_day`

Migration `20261221000600_document_business_day.sql` added `business_day` and says in its own
header that "every report reads that value". Nothing in `reporting_service` did: all four reports
(sales, P&L, customer analytics) filtered `created_at >= :f AND created_at < :t_excl`, i.e. the
timestamp cast in the database session's timezone. The Z reads `business_day`.

They are equal on a quiet device and diverge exactly when it matters: a sale issued at 00:10 into a
drawer that opened the previous day, or a device whose timezone setting or clock changed under an
open shift. The number is then in one day on the sales report and another in the Z, and the day the
manager closes is the wrong one.

Proof, before the fix: `test_a_reports_day_is_the_documents_business_day_not_its_created_at` and
`test_the_profit_and_loss_and_customer_reports_file_the_sale_on_its_business_day` — the till said
`30.00` for yesterday and `0.00` for today, the reports said `0.00` and `30.00`.

Note on the fix's shape: `business_day` cannot be edited after the fact (the append-only guard
allows `created_at`, `status` and `customer_id` to move on an invoice, not the day it belongs to).
A document that belongs to another day therefore has to be CREATED there, which is what the tests
now do through `tests/business_day_support.issued_on`.

### D3 — `by_payment_method.count` counted two different things

In the same query, `count` was invoices for a single method and invoices for "mixed". After D1's fix
the meaning is stated in the code and the tests: invoices for a single-method row, tender lines for
the methods a split sale used — the Z's own meaning (`cashier_service.py:863`).

### D4 — Nothing compared a report to the till

The comparison that catches D1 and D2 existed nowhere as a test. It is now a standing test file,
`tests/test_reports_reconcile_till.py`, whose header states the invariant: every report that states
a cash figure must equal the till for the same day and branch. Any report added later that states
one gets a row there.

### D7 — The returns leg: the report claimed cash that never left the drawer

`by_refund_method` summed `returns.total` per refund method. A return of a sale on account
does not pay money out: it cancels debt, recorded as a negative `credit` tender on the credit
note (`return_service.settle_refund`). The till has always netted that (`refunds_cash` = the
note minus the relief); the report did not. On a 30.00 return of a 60.00 credit sale the
report said 30.00 left a drawer that paid nothing, and a day reconciled against it is short
by exactly the debt that was cancelled.

Proof: `test_a_return_of_a_credit_sale_is_debt_relief_on_both_sides` - report `30.00`, till
`0.00`. After: both `0.00`, the relief is its own summary figure `refunds_debt_relief`, and
the identity `Σ by_refund_method + refunds_debt_relief == refunds_total` holds (asserted),
so net sales - which needs the full credit - still balances.

### D5 — No figure on any screen can be opened

The specification's centrepiece: "كل رقم في التقارير يجب أن يكون قابلًا للانتقال إلى التفاصيل التي
تكوّنه". Today a figure is a string in a card. The only exceptions are the customer file (one
customer deep) and the audit log (which does not know which figure you came from).

## 2b. The till's figures, and who states each one

The comparison test (`tests/test_reports_reconcile_till.py`) enumerates the Z-report's own keys
rather than the reports that happen to exist, and fails on a key nobody has decided about. As of
this audit, the 31 keys `day_report` returns are classified as follows. The same classification is
machine-checked in the test, so this table and the code cannot drift apart silently.

| Till figure | Stated by |
|-------------|-----------|
| `total_sales` | sales report `summary.gross_sales` |
| `net_total_sales` | sales report `summary.net_sales` |
| `refunds_cash`, `refunds_card` | sales report `by_refund_method` (money out per method, D7) |
| `refunds_debt_relief` | sales report `summary.refunds_debt_relief` |
| `total_refunds` | sales report `summary.refunds_total` |
| `total_expenses` | profit & loss `summary.expenses_total` |
| `cash_in_session`, `cash_outside_sessions`, `card_in_session`, `card_outside_sessions` | sales report `by_payment_method` (whole day) |
| `collections_cash`, `collections_card` | the phase 6 debt report (`debt_report.collections_by_method`) — joined the comparison when that route landed |
| `drawer_cash_in`, `drawer_cash_out` | **nobody yet** — planned: a drawer movements report a pharmacy owner can read against the Z. It is named work in this phase, not a permanent hole: the movements exist in `cash_movements` and the Z already totals them, so the report is a listing, not new accounting |
| `expenses_cash`, `expenses_card`, `expenses_bank_transfer` | P&L states the total only; per-method expenses are not reported |
| `refunds_store_credit`, `refunds_exchange` | no report; visible on the customer's store-credit statement and on the exchange's credit note |
| `credit_sales`, `store_credit_sales`, `exchange_sales` | the sales report's tender split covers the same money, under the method names, not under these lines |
| `vat_on_sales` | sales report `summary.tax_total` |
| `vat_on_returns`, `vat_net` | no report (the P&L is net of VAT but does not state VAT on returns) |
| `invoice_count` | not comparable: the Z counts tender lines for a split sale, the report counts invoices |
| `date`, `ereceipt_state`, `ereceipt_unsigned_count`, `sessions` | not figures |

## 3. The drill-down map

For each figure the reports state, the key that lists its constituent operations. Every one of these
is a filtered list over an indexed column, not a new aggregation:

| Figure | Operations behind it | Key |
|--------|----------------------|-----|
| Gross sales, invoice count, average invoice | completed invoices | `invoices(branch_id, business_day)`, `status='completed'` |
| A payment method's total (cash, card, wallet, …) | tender lines | `payments(invoice_id)` where `method = :m`, plus single-method invoices where `payment_method = :m` |
| Discounts | invoices carrying `discount_amount > 0` | `invoices.discount_amount`, `manual_discount_percent`, `discount_approved_by` |
| Refunds, refund count, refund method | credit notes | `returns(branch_id, business_day)`, `refund_method` |
| A product's revenue / quantity | sale lines | `invoice_items.medication_id` → `invoice_id` |
| COGS and margin | sale lines' frozen cost | `invoice_items.unit_cost` (D3 basis, snapshot) |
| An employee's sales, count, average | invoices they wrote | `invoices.created_by = :user` |
| An employee's returns | credit notes they wrote | `returns.created_by = :user` |
| An employee's collections | ledger entries they wrote | `customer_ledger_entries.created_by = :user`, `entry_type='collection'` |
| Cancellations | cancelled invoices | `invoices.status='cancelled'`, `updated_by` |
| A customer's spend | their invoices and credit notes | `invoices.customer_id`, `returns.customer_id` |
| A customer's debt | the receivables sub-ledger | `customer_ledger_entries.customer_id` (signed amounts) |
| Outstanding debt, ageing | credit sales and collections | `customer_ledger_entries(branch_id, customer_id, business_day, entry_type)` |
| Collections | ledger collections | `entry_type='collection'`, `method`, `cash_session_id` |
| Return reasons | credit notes' reason | `returns.reason` |
| Exchanges | exchange rows linking a credit note to the replacement sale | `exchanges(return_id, new_invoice_id, original_invoice_id)` |
| Stock on hand | the ledger's balance per batch | `medication_batches(branch_id, medication_id)`, `stock_movements` |
| Cash in the drawer | tender lines in a session | `payments.cash_session_id`, `cash_movements.cash_session_id` |

Two rules the build follows, taken from the map:

1. A drill endpoint returns the SAME total as the figure it was opened from, computed over the
   filtered set rather than the page. A test asserts the identity for each figure.
2. A figure that cannot be drilled is a figure whose key does not exist yet. The map above is why
   the build does not need a new table for anything except the ageing allocation (D6 below).

### D6 — Debt has balances but no ageing, and the ledger has no allocation

`receivables_service.debtors` (`:478`) returns each customer's balance — the ledger's sum — which is
exact. There is no ageing, no overdue, no partially-paid, no collections report, and no allocation
of a collection to the invoices it settles: `customer_ledger_entries` carries `invoice_id` on a
credit sale and usually NULL on a collection ("on account"). Ageing therefore has to be computed by
allocating each customer's collections oldest-document-first, which is the convention the debts
phase uses; the report states that it is doing so rather than presenting the result as if the
database recorded it.

## 4. Gap list against section 9 of the specification

| Spec item | Today | Verdict |
|-----------|-------|---------|
| A. Executive dashboard | none — the home page is a launcher, and each figure lives on a different tab | build |
| B. Employee reports | sales-with-times and drawer sessions on the employee page (phase 1 lane); no report of discounts, cancellations, collections or a trend | build |
| C. Customer reports | top spenders + recency (RFM-lite); no active/inactive split, no frequency, no debt column, no returns log | extend |
| D. Sales reports | by day/week/month/year, by payment method (D1), top items; no by-employee, by-customer, by-branch, no cancelled invoices, no mixed-tender view | extend |
| E. Debt reports | balance per customer only (D6) | build |
| F. Returns reports | none as a report; returns exist as operations (`return_service.list_returns:1129`) | build |
| G. Analytics & drill-down | none (D5) | build |
| H. Advanced filtering | date range, branch, granularity, top-N, skip/limit on two reports | build |
| I. Export | CSV on four reports; no Excel, no PDF | extend |

PDF: no server-side PDF writer exists in the API and adding one (reportlab/weasyprint) is a new
runtime dependency for a desktop bundle that is already large. The product already prints from the
browser (the receipt and the tax bundle). The build ships CSV and XLSX server-side and leaves PDF to
the browser's print path on the analytics screen, which is a decision to record, not a gap to hide.

## 5. What the build will be

One read-only analytics layer over the same tables, so no number is computed twice:

- `services/analytics_service.py` — executive summary, employee performance, sales breakdown by
  dimension, debt ageing, returns analysis, and the operation lists that every figure opens into.
- `routers/analytics.py` — the routes, each gated on the permission of the data it exposes
  (`reports.sales`, financial for margin, `reports.export` for files), each figure carrying the
  `drill` descriptor that names the endpoint and the filters that reproduce it.
- Every drill endpoint's `totals` is computed over the filtered set and asserted equal to the
  figure it was opened from, in `tests/test_analytics_drill.py`.
- The tender rule of D1 and the day rule of D2 apply to the new layer by construction: it reads
  `business_day` and the tender lines.
- CSV and XLSX exports for every analytics report, permission-gated the same way.

## 6. What this audit could not prove, and by whom

- The permissions half of the employee and customer surfaces has not run against IAM's real
  signatures in this environment; the analytics routes use the same `require_permission` dependency
  as the existing reports, so the risk is the tier choice, not the mechanism.
- The database used for this work is PostgreSQL 16 with a local stub for `pgcrypto` (the bundled
  server has no contrib), against a schema built from this repository's migrations. The project's
  gate runs PostgreSQL 17. Nothing in the reports uses a 17-only feature, but the gate is the
  authority.
- Phase 5 (returns) adds the approving employee and the previously-returned quantity. The returns
  report here reads what exists (executing employee, reason, refund method, condition, exchange
  link) and does not invent the approver.
