---
name: pharmaos-money-pos-invariants
description: >-
  Use when a change touches invoices, payments, returns, stock, cash sessions, loyalty or a financial
  report. Holds the five invariants this product cannot break - whole piastres with one rounding rule,
  the Egypt business day, a document number that survives concurrency, idempotent money actions - and
  stops for an owner decision rather than guessing one.
---

# Money and POS invariants

This is the part of the product where a green branch can still be wrong. Ruff and bandit do not see a
double-posted sale.

> **THE RULE THIS FILE IS UNDER, the same one in all six `pharmaos-*` skills.** A fix that would change
> commercial behaviour - pricing, tax, stock, permissions, licensing - stops immediately and comes back
> as a decision the owner has to make. The agent fixes quality and security. It does not invent business
> rules. Here that rule is not a formality: almost every change in this area is one.

## Use when

- A change touches `apps/api/src/pharmaos_api/services/` for sales, returns, exchanges, purchases,
  receivables, stocktake, expenses, cash sessions, loyalty or reports, or a router that reaches them.
- A change touches a money column, a total, a rounding call, a `business_day`, a document number, or an
  idempotency key.

## The five invariants, and where each one lives

1. **Money is whole piastres, and there is one rounding rule.**
   `apps/api/src/pharmaos_api/money.py`: every amount is a multiple of 0.01 EGP and the rule is
   `ROUND_HALF_UP`, named explicitly at every `quantize`. `docs/money-rounding.md` is the written rule and
   the module is its only implementation. Half-even is the interpreter default and is wrong here: it
   rounds 5.025 to 5.02 where the till, the accountant and the printed total all say 5.03. Quantity is not
   money and keeps its own precision. `apps/api/scripts/check-money-rounding.py` and the `check:fixture-money`
   gate are the mechanical half.
2. **One business day, Egypt's clock.** `apps/api/src/pharmaos_api/timeutil.py`: `pharmacy_today()` resolves
   the day in `Settings.device_timezone` (Africa/Cairo by default, DST included), never `date.today()` and
   never UTC. Expiry, FEFO, number prefixes and day reports all mean that day.
   `apps/api/tests/test_no_naive_today.py` fails when a test computes the host's today instead, against a
   recorded per-file backlog that may only fall. A boundary test is a midnight test, not a 12:00 one.
3. **A document number that survives concurrency.** `apps/api/src/pharmaos_api/services/numbering.py`:
   `document_number_counters` holds the last value per (branch, kind, day) and allocation is a single
   `INSERT ... ON CONFLICT DO UPDATE ... RETURNING`, so two tills cannot take one number. `count(*) + 1`
   is the defect this replaced: a deleted invoice makes the next sale compute a number that already
   exists, and `UNIQUE(branch_id, invoice_number)` turns that into a 409 loop for the rest of the day.
   The unique index is the backstop; `resync` is the recovery.
4. **Money actions are idempotent under retry.** `apps/api/src/pharmaos_api/services/idempotency.py`, and on
   a sale the `idempotency_key` plus `idempotency_fingerprint` pair (`sales_service.py`): a replay returns
   the row it already made, and a different fingerprint under the same key is refused rather than silently
   applied. The same shape exists on the other money paths - stocktake and opening approval, stock receipt,
   batch edit, purchase-return post, supplier payment, loyalty - because each of them was once applied twice.
5. **One rule for invoice, returns and reports.** A rounding or discount rule that the invoice applies and
   the return does not is two rules. If a report and a receipt disagree by a piastre, that is the finding,
   and the answer is the one written rule, not a second rounding call.

## Checklist

- [ ] No `float` in a money path. `Decimal` built from a string, `quantize(..., ROUND_HALF_UP)`.
- [ ] Totals computed server-side. A client-supplied total, discount or tax amount is not trusted.
- [ ] The day comes from `pharmacy_today()`, and a test crosses midnight with an injected `now`.
- [ ] A concurrency test takes two numbers in one branch-day and shows them different.
- [ ] A retry test runs the action twice with the same key and shows one row, and twice with a different
      fingerprint and shows a refusal.
- [ ] No check-then-act without a transaction or a constraint behind it.
- [ ] The report path uses the same helpers as the invoice path.

## Limits

- **Do not change a rule to make a test pass.** Prices, tax rates, the loyalty redemption value, refund
  approval thresholds, what a closed period means, what oversell does: each is the owner's decision and
  each is already written somewhere in this tree. Report it, do not pick one.
- No rounding "fix" that moves an existing figure by a piastre without naming the document it moves.
- No reversal dated back into a signed month (`supabase/migrations/20261230009000_a_reversal_is_dated_in_the_open_period.sql`
  is the rule and its reason).
- No disabling an invariant guard to get a patch through (`tools/preflight/invariant-guards.txt` is the list).

## The report

The numbers on both sides. A money change is evidenced by the row before and the row after, the totals
recomputed, and the test that fails without the fix. "Tests pass" is not evidence about a balance.

## What this file does not own

`skills/pharmaos-postgres-migrations/SKILL.md` owns the schema a money table lives in.
`skills/pharmaos-testing-static-analysis/SKILL.md` owns the tests. `skills/claim-review/SKILL.md` is the
lane that tries to break a money claim before it is reported done.
