# Phase 2 — Acceptance Criteria Harvest (P2-M12)

Maps the Phase-2 acceptance criteria (pharmaos.md §Phase-2, CLAUDE.md) to their
implementation and the automated tests that prove them. **`pharmaos.md` is not in this tree** - this line
cited it as the source of the criteria, and the criteria themselves are below, so the citation is kept and
its absence is named rather than the reference deleted: an acceptance document pointing at a document
nobody can open is a reader's dead end, and saying so is the smallest honest repair. Verified on `main` with
the full gate set green (migrations up/down/re-up ×24, ruff/black/mypy strict,
229 pytest on PostgreSQL 17, and the JS toolchain in CI).

| Acceptance criterion (spec)                                                                          | Status             | Where                                                                                                                           |
| ---------------------------------------------------------------------------------------------------- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------- |
| Full supplier management + purchase orders (request → approve → receive, 2D goods-in)                | ✅                 | M1/M2 · `purchase_service` · `test_purchases_*`                                                                                 |
| Batch tracking: expiry alerts 30/60/90, auto-quarantine, batch reports                               | ✅                 | M4 · `inventory_service` · `test_batch_tracking_m4`                                                                             |
| FEFO enforced; sale of a quarantined/expired batch blocked (E-STK-002)                               | ✅                 | `sales_service` FEFO + guard · `test_batch_tracking_m4`                                                                         |
| Customers + loyalty (earn + **redeem as discount**)                                                  | ✅                 | M5 + review C3 · `customer_service` · `test_customers_m5`                                                                       |
| VAT per `tax_profiles`, shown on the invoice/receipt                                                 | ✅                 | M6 · `tax_service` · `test_vat_m6`                                                                                              |
| Full credit-note return flow; original invoice never modified (rule 14)                              | ✅                 | M7 · `return_service` · `test_returns_m7`                                                                                       |
| Returned stock disposition — quarantine by default (pharmacist review)                               | ✅                 | review C6 (plan D3) · `settings.returned_stock_to_active`                                                                       |
| Prescriptions + **append-only** controlled-substance register (never deleted)                        | ✅                 | M8 · DB trigger · `test_prescriptions_m8`                                                                                       |
| Expenses + categories; cash expenses reconcile with the cashier Z-report                             | ✅                 | M9 + review C5 · `expense_service`/`cashier_service`                                                                            |
| 2D pack scan → capture serial/batch/expiry (receive) → linked at dispense                            | ✅                 | M3 + review C1/C2 · `pack_serial_service` · `test_pack_serials_m3`                                                              |
| Duplicate pack serial rejected (decree 804 — E-TT-002); serial↔batch match at dispense (E-TT-003)   | ✅                 | `pack_serial_service` · `test_pack_serials_m3`                                                                                  |
| ETA e-receipt: 24h offline → queue accumulates → drains fully, no loss; QR carries the UUID          | ⚠️ not provisioned | `eta_enrolled` defaults false; ETA transport is implemented; no branch has credentials configured; synthetic-only print fixture |
| EDA track & trace: 2D scan → capture → **reported event**; offline backlog drains; pre-launch import | ✅ (simulator)     | M11 · `tt_service` · `test_tt_events_m11`                                                                                       |
| Full permission-matrix test suite; CSRF on every mutation                                            | ✅                 | `test_rbac` + per-milestone permission/CSRF tests                                                                               |

## Compliance gate (committed architectural decision)

ETA and EDA use ports/adapters, but a local simulator is not a filing. The
country tax profile says which tax system applies in Egypt. It does not mean a
pharmacy branch enrolled with ETA. `settings.eta_enrolled` records that
branch-level enrollment. No branch has ever filed an ETA e-receipt through this
product, so the migration sets every existing settings row to not-enrolled.

The ETA HTTP transport is implemented: it signs and submits receipts and
fetches receipt status. ETA status `Valid` means validated; `Invalid` and
`Cancelled` mean invalid and preserve the authority's reasons. A 404, 429 or
5xx during lookup is retryable, not a validation verdict. No branch has ETA
credentials configured today, so enrollment cannot be enabled. The simulator
is unreachable in production because `compliance_simulator_enabled` defaults
to false. The feature is implemented, but no branch is provisioned to use it.

The M10 e-receipt acceptance tests use an explicitly synthetic enrolled
fixture that bypasses readiness only to exercise stored outbox/print
composition. No live setup can currently produce that fixture. It demonstrates
print composition only, not live enrollment or ETA filing.

Ordinary, non-enrolled receipts print no QR at all. The former local
`PHARMAOS|invoice|total|currency|timestamp` QR was a plausible-looking summary,
not an ETA portal receipt; it has been removed. An inspector or customer could
scan it and see something that reads like a receipt while ETA had never heard
of the invoice. Absence is checkable; a counterfeit is only checkable by
someone who knows what the real portal page looks like.

The ETA Receipt Issuance FAQ states the QR template as:

> `{URL}#Total:{Total},IssuerRIN:{Registration Number}`

The URL uses the portal receipt path `/receipts/search/{UUID}/share/{ReceiptDateAndTime}`;
the issue time is UTC. The FAQ's example uses
`http://invoicing.eta.gov.eg/receipts/search/{UUID}/share/{ReceiptDateAndTimeUtc}`.
The product's synthetic enrolled fixture builds this content from the stored
issue payload. The UUID is printed on two lines to fit the 42-column thermal
width. Source: https://sdk.invoicing.eta.gov.eg/receiptissuancefaq/

The branch licence number is optional receipt-template data in
`Settings.license_number`. `receipt_service.load_invoice_receipt` maps the
branch setting, and the renderer prints it only when nonblank. The Egyptian
receipt compliance spec does not list a pharmacy licence number as mandatory.
A blank setting is therefore an owner-entered value, not a code gap.

The tax-registration rule follows the supplied Egyptian compliance spec, §1
item 1: seller RIN is required even for exempt baskets and must be nine digits.
The settings validator normalizes Arabic-Indic and ASCII digits and rejects
malformed nonblank values. Ordinary, non-enrolled branches may leave it blank
and print the explicit missing-registration band; enrolling is refused until a
valid RIN is saved.

## Ratified deviations (kept, per the Phase-2 plan)

- **Printing** is network ESC/POS from the API (TCP 9100), not Electron main
  (D8) — revisit after the on-device pilot.
- **Expired batches** use the distinct status `expired` (not `quarantined`),
  both blocking sale (D4).

## Remaining before production (unchanged from Phase 1)

On-device pilot (`docs/pilot-checklist.md`), Supabase link (D2), backup cloud
bucket (D5), and real ETA/EDA credentials.
