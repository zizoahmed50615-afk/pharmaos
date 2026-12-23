# Employees phase — the event foundation, and the page it serves

One page for the two things a later wave needs: why the shared event foundation looks the way it
does (and what was rejected), and what the employee screen shows, section by section, with the
field each section reads and its empty state.

---

## 1. What the tree already recorded, and what it could not answer

`audit_logs` has been append-only by trigger since the first schema, TRUNCATE-guarded, hash-chained
and sealed into anchors on a cadence. Every audited act already records **who** (`actor_user_id`
plus a username snapshot), **when** (`created_at`), **why** when the writer said so
(`metadata.reason`) and **what** (`entity_type` + `entity_id`) — one entity per row.

That answers "who did this to that document". It cannot answer "open this person and read the whole
chain", because a sale touches an employee, a customer, an invoice, its tender rows and the batches
it drew down, and the row names exactly one of them. The workaround — matching metadata keys that
each writer spells differently — is not a query, it is a guess.

## 2. The design

**One ledger, one projection.** `audit_event_links` holds `(audit_id, entity_type, entity_id,
relation)` with `relation` in `actor | approver | subject | counterparty | source | result |
context`. It carries no money, no text and no actor of its own, so it cannot disagree with the
ledger about what happened; it is append-only, and its foreign key makes a link without its event
impossible.

**Every writer gets the two links every event has.** A trigger on `audit_logs` INSERT derives the
`subject` and `actor` links, so the dozens of existing `audit_service.record` call sites are linked
without being changed. This was not a precaution: `return.created` was writing no return link at
all, because the return service calls `audit_service.record` directly and always has. That is not a
defect in `return.created` — it is the shape of a system where each writer remembers. The trigger
means nobody has to. The helper (`services/event_log.record`) adds the links only the caller knows:
the customer, the tender rows, the approver.

**The reader is one function.** `services/timeline_service.for_entity(entity_type, entity_id, …)`
returns `{entity, window, entries, total, next_offset}`; `for_employee` is the same call with
`('employee', user_id)`, and a customer timeline is the same call with `('customer', id)`. Each
entry carries:

| field | meaning |
| --- | --- |
| `source` | which append-only record it came from (`audit` today) |
| `sequence` | the ordering key: `chain_seq` for the ledger |
| `at` | when it happened |
| `action`, `family` | what happened, and the audit screen's filter group |
| `role` | what the READ entity was to this event: actor, approver, subject, counterparty… |
| `actor`, `approver` | who did it, who authorized it |
| `reason` | why, when the writer recorded one (non-blank or refused) |
| `entity`, `links`, `subject_label` | what it touched, and the subject in a person's words |
| `amount`, `currency_code`, `amount_direction` | money, its unit, and whether it came in or went out |

**Ordering is part of the contract, not each reader's choice.** The sort key is
`(at DESC, source ASC, sequence DESC, id DESC)`. A source may not order by `created_at` alone:
`NOW()` is the transaction clock, so rows written in one transaction share it to the microsecond and
a timestamp-only order hands the tie to a random UUID. A test writes four events in one transaction
and asserts one shared timestamp and a deterministic order.

**Direction is not the sign.** A refund is negative because the ledger is a sum; a collection is
"money in" whatever its sign. `amount_direction` is set from what happened, and `None` means the
source did not say — a screen must not infer it from the sign.

### Alternatives rejected

* **A separate `operation_events` table.** Two histories is the defect this codebase keeps finding.
  The chain, the anchors, the export record and the audit screen would all have to learn the second
  one, and the first time they disagreed nobody could say which was right.
* **Links inside `metadata`.** `jsonb` is queryable and the chain hashes it, so this was tempting.
  Rejected because a jsonb array has no foreign key, no per-row uniqueness and no index that answers
  "everything that touched this invoice" without scanning the ledger's metadata.
* **Cancellation columns on `invoices`.** The tree freezes an issued invoice (`forbid_financial_update`
  allows only status, customer, created_at and bookkeeping to move), and that rule is right: the
  amounts and lines are what the customer and the tax authority hold. So the cancellation is its own
  append-only row (`invoice_cancellations`) and the invoice moves one column, to `cancelled`.
* **Employment columns on `users`.** `users` is the account: written by authentication on every
  login and by the IAM engine on every permission change. Employment changes on another rhythm, by
  another permission, and a terminated person's history must stay readable after the account is
  switched off. Hence `employee_employment`, with `hire_date` left NULL on backfill rather than
  invented from the account's creation date, and `record_source` saying which it is.
* **Linking only the writers migrated to the helper.** See §2: it produced a ledger where the answer
  depended on which service wrote the row.

---

## 3. Page brief — the employee screen

Reading order is the order a manager thinks in: who is this, what have they been doing, what did it
come to, and what can they still do. One route carries the page (`GET /api/v1/staff/{id}`), and the
timeline is its own paged route because it is unbounded.

**1. Header — overview** (`overview`, `profile`, `employment`)
Name, username, phone, role and its Arabic name, branches, account state, employment status with
the day it started, hire date, job title, last activity, and four counters (invoices, returns,
cancellations, drawers).
*Empty state:* "no hire date recorded" for a NULL `hire_date` — never a date derived from the
account. A person with no activity shows zeros and "no activity yet", not a blank block.

**2. Employment history** (`employment.history`, oldest first)
Each change: when, what changed (from → to), the reason, and who made it.
*Empty state:* "no employment changes recorded" — for an account created before the record existed,
that is the truth.

**3. Sales history** (`sales_history`)
Per sale: invoice number, day, customer name, line count, subtotal, discount, net of discount, tax,
total, paid, due, returned total, payment method, and state (`completed`, `partly_returned`,
`cancelled`). Totals above the list: count, total, discount total.
*Empty state:* "no sales in this window", with the window named.

**4. Financial activity** (`financial_activity`) — four groups, never merged
`created` (the tenders of the sales they made, by method), `performed` (refunds they paid out,
collections they took), `approved` (cancellations, returns, discounts they authorized, with the
cancelled value), `received` (payments they took at the counter, by method, whoever sold the goods).
*Empty state:* per group — "did not take any payments" is different from "no sales".

**5. Returns and cancellations** (`returns_and_cancellations`)
Returns: number, day, original invoice, total, refund method, reason, line count, damaged lines,
approver (or "under their own permission"). Cancellations: invoice, reason, total, when, who
performed it, who approved it, and which of the two this person was. Exceptional discounts: invoice,
amount, manual percent, approver.
*Empty state:* "no returns" / "no cancellations" — never a list that mixes the two.

**6. Activity timeline** (`GET /staff/{id}/timeline`, paged)
Newest first by sequence. Each row: time, action, family, role (actor / approver / subject), the
subject label, the amount with its currency and direction, the reason, and the approver.
*Empty state:* "no recorded activity in this window"; the page says which window.

**7. Performance analytics** (`analytics`, and `GET /staff/{id}/analytics?period=`)
Sales count, total, average invoice, tax, discount, customers served, returns, cancellations,
collections, top products, and a trend by day/week/month.
**The comparison sentence sits above the figures, not under them**: `comparison` gives the shifts,
the days worked and the branches the numbers were earned in, and `comparison_note` says in one line
that a total is not a fair ranking on its own. A manager who has already read a ranking has already
formed the judgement.
*Empty state:* every figure zero, average `null` (not 0.00), and the note still present.

**8. Sessions** (`sessions`)
Paired mobile devices (platform, issued, last seen, expires) and open drawers (branch, day, opening
float). *Empty state:* "no active sessions" — an enabled account with no session is normal.

---

## 4. What is not here

* **No screen.** The web app is untouched by this phase: the API above is ready and nothing in the
  product renders it yet. Nothing in this phase should be described as visible to a pharmacist.
* **No full-suite run at any tip.** Each patch is proved by the targeted files named in the report,
  run against a real PostgreSQL 17 on a tree built from the patches themselves.
* **Not attempted:** e-receipt credit notes for a cancellation (a cancelled invoice whose receipt is
  still `pending` is retired from the queue; one already `submitted`/`accepted` refuses cancellation
  and points at the return flow), and any change to the permission matrix — `sales.cancel` already
  existed and now gates something.
