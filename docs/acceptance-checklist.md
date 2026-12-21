# Acceptance checklist, POS

Every line is marked **pass**, **fail**, or **unverified**. A line is only marked
pass where the measurement exists at the width it names; where a width was not
measured, the line says so rather than generalising from the other one. The commit
each measurement was taken at is named, because a pass at an old commit is not a
pass at the current tree.

Legend: `390` and `1440` are the capture viewports, 390x844 and 1440x1000.

Statuses: **pass**, **fail**, **unverified**, and **absent**. `absent` is not a synonym for
`fail`: it records that no row covered the requirement before it was written, which is a
fact about this document rather than about the tree. Six rows use it (V1, M1 to M5).

### How a row was established

A status says what was found; it does not say how, and the three ways are not
interchangeable:

- **measured** - a capture or a probe read the thing at a width the row names, and the
  evidence column carries the numbers and the commit.
- **read from source** - the code or a test was read and the row states what it does. No page
  was looked at, so "implemented" is this kind and never the first one.
- **read from a gate** - a gate said so. The weakest of the three, because a gate's output is
  a pointer to the file rather than a diagnosis, and because a gate that did not run says
  nothing at all.

The numbered rows below do not carry the marker yet. Until they do, the evidence column is
where the answer is, and a row whose evidence names a capture and a commit is the first kind.
New rows carry the word; retrofitting the rest is a pass of its own and is not done by
inferring it from the wording.

**A count needs its document as well as its tree.** On 2026-12-19 "59 register rows" and "55
acceptance rows" were quoted at each other as a contradiction; they are two documents, both
correct, and the reconciliation nearly produced a defect. A number with no document is the
same failure as a ratchet with no commit.

## The sentence the rows below are instances of

**Absence is never a result.** Where the product does not know, could not check,
found nothing, or has nothing yet, it says which of those it is and what the person
can do next. It never presents not-knowing as an answer.

Three defects in one week were that rule in different clothes: an interaction panel
that would have said there are no interactions when it meant it had not checked; a
returns log whose empty state said there were no returns and named nothing to do
about it; and a placeholder that read as an invoice already found. A reviewer
holding a screen nobody wrote a row for can apply this sentence to it, which is why
it sits above the rows rather than inside one.

## Layout and controls

| #   | Requirement                                                        | 390      | 1440           | Evidence                                                                                                                                                                                           |
| --- | ------------------------------------------------------------------ | -------- | -------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| L1  | The cart list is the scroller with real travel at narrow width     | **pass** | n/a by design  | S3 travel 346px, S5 travel 3165px, card client 384; at 1440 the card is uncapped and the page scrolls (`b4b6244`)                                                                                  |
| L2  | No row control intersects the totals bar at rest                   | **pass** | **unverified** | A/B probe S3: 0 of 14 controls intersect, 9 visible and in viewport (`4000260`)                                                                                                                    |
| L3  | Every row control is reachable and hit-tests to itself             | **pass** | **unverified** | A/B probe: 14/14 in S3, 82/82 in S5, 0 blocked (`4000260`)                                                                                                                                         |
| L4  | A running total is on screen at rest                               | **pass** | **pass**       | header 403-426 at 390; bar 778-884 at 1440, both inside the viewport (`6e958f3`)                                                                                                                   |
| L5  | The narrow total equals the bar's, currency included               | **pass** | **pass**       | pack check in every cart state; header hidden at 1440 and the a11y tree announces one total (`6e958f3`)                                                                                            |
| L6  | The total tracks a live sale                                       | **pass** | **unverified** | +12.50 then −37.50 with header equal to bar at every step, S3 and S5 at 390 (`6e958f3`)                                                                                                            |
| L7  | The parked dialog does not clip and does not scroll                | **pass** | **pass**       | dialog client 435 = scroll 435 at 390, cards 308 inside 358, 8px apart; client 245 = scroll 245 at 1440 (`9923a0e`)                                                                                |
| L8  | The hidden layout is out of the focus order                        | **pass** | **pass**       | focusables in cards empty at 1440, in the table empty at 390 (`9923a0e`)                                                                                                                           |
| L9  | The stock cue does not move rows or the pay button when it appears | **pass** | **pass**       | S14 assertion: row tops 0, row heights 0, pay 0, notice height 0, doc height 0 at both widths (`b4b6244`). Negative control, reserve removed: row 1 +32px, row 2 +33px, pay +11px (`b4b6244`, red) |

## Semantics and announcements

| #   | Requirement                                                                    | 390      | 1440           | Evidence                                                                                                                                                                                                                                                                                                                |
| --- | ------------------------------------------------------------------------------ | -------- | -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| S1  | The pay button's accessible name carries the amount                            | **pass** | **pass**       | `دفع (F4) — الإجمالي: 316.25 ج.م` from the AX tree (`3278576`)                                                                                                                                                                                                                                                          |
| S2  | Exactly one live copy of the blocking sentence                                 | **pass** | **pass**       | liveCopies 1 in S3 and S5; the assertion fails a second copy (`ddca3b8`)                                                                                                                                                                                                                                                |
| S3  | The blocking sentence is in the first viewport                                 | **pass** | **pass**       | top 244 at 390, 235 at 1440, both in view (`98e297b`)                                                                                                                                                                                                                                                                   |
| S4  | The prescription chip is in the first viewport                                 | **pass** | **pass**       | top 457 at 390, 437 at 1440 (`98e297b`)                                                                                                                                                                                                                                                                                 |
| S5  | One announcement per quantity change                                           | **pass** | **pass**       | announce sidecar: announced 1, region polite, before null, after the new amount, in viewport (`3225aad`)                                                                                                                                                                                                                |
| S6  | The blocking sentence speaks when the page changes                             | **pass** | **pass**       | S13: 1 live copy and pay disabled before, 0 after, in-cart copy gone, announced 1, types childList and characterData (`ab146cd`)                                                                                                                                                                                        |
| S7  | The unchecked line has its own sentence, not the blocking one                  | **pass** | **pass**       | separate template and element; blocking notice null while the unchecked sentence is shown (`69e9c08`)                                                                                                                                                                                                                   |
| S8  | The stock cue is distinguishable without colour                                | **pass** | **unverified** | dashed border plus the word at 390; the clear row beside it carries no cue (`d538caf`)                                                                                                                                                                                                                                  |
| S9  | CHECKING is distinct from UNKNOWN                                              | **pass** | **pass**       | slow fixture: `جارٍ التحقق من الرصيد` with 0 cues, then the unchecked sentence with 1 cue, one announcement across the sequence (`d538caf`)                                                                                                                                                                             |
| S10 | The reverse transition (a clear line becoming blocked) is measured on the page | **pass** | **pass**       | the reverse-transition scenario in `pos-round-2.md` (its S11, not this table's) at qty 12 clear, press + to 13: notice 38px at 390 and 19px at 1440, card +42/+0, rows +42/+23, pressed plus +64/+30, pay +42/+23, pressed row's own warning +22/+14; notice's own share isolated by removing it: 42 and 23 (`b4b6244`) |
| S11 | A count of items is spelled in the Arabic band for that count                  | **pass** | **unverified** | helper asserted at 1, 2, 3, 4, 10, 11, 25 (`1219753`); page at 390 renders the dual in notice and banner, 1440 not shot                                                                                                                                                                                                 |
| S12 | The unchecked notice keeps one line between CHECKING and UNKNOWN               | **pass** | **pass**       | 19px in both states at both widths; it counts lines instead of naming them (`b4b6244`)                                                                                                                                                                                                                                  |

## Values and their basis

**A value on screen names the time-base it came from.** A page can hold the same
number three ways: live (the catalogue today), frozen at receipt (the cost and price
that were true when the goods arrived), and as-typed (what a person entered, which is
neither). They are all correct and they answer different questions, so a screen that
mixes them must label which one the reader is looking at. The rule is not "show the
right one": it is "say which one this is".

| #   | Requirement                                                     | Status     | Evidence                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| --- | --------------------------------------------------------------- | ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| V1  | Every figure whose basis can differ is labelled with that basis | **absent** | No row covered it before 2026-12-18. Counter-example, and the reason the rule exists: a column headed "price" with no basis is wrong even when the number is right, because the reader supplies the basis they care about. The inventory drawer produced the same defect three times on one page - a live field named over a frozen value, a receipt-frozen sell price beside a live catalogue price, and a typed entry belonging to neither - which makes it a class, not an incident. |

## Stock correctness

| #   | Requirement                                                                 | Status   | Evidence                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| --- | --------------------------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K1  | A quantity one past available still sells, and the row says what is on hand | **pass** | qty 12 clear, 13 sells: the row names the available quantity and Pay stays enabled - the warning is information, not a permission (`20261218000100`)                                                                                                                                                                                                                                                                                                                                                                                               |
| K2  | The guard is unit-tested and the tests bite                                 | **pass** | 8 tests; removing the comparison turns 4 red and leaves 3 green (`b57db78`, `69e9c08`)                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| K3  | The short-stock message gives a dispensible count                           | **pass** | 3 strips against 29 tablets flags the line, reporting 29 قرص and 2.9 شريط (`69e9c08`)                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| K4  | The server sells an oversell and records the variance                       | **pass** | the stock row goes to ZERO and never negative, and one `oversell_variances` row names the invoice line, the medicine, the quantity sold, what the shelf covered, the shortfall and its value frozen at the last known batch cost, written in the sale's own transaction; a return against the unbatched part accumulates in `shortfall_returned` and never moves a stock row; `test_oversell_report_reads_outstanding_not_shortfall`, `test_oversell_variance_lines.py`; a lot held for a return still refuses with `E-STK-002` (`20261218000100`) |
| K5  | Absent stock is visible rather than silent                                  | **pass** | the row carries the sentence as well as the cue, so the absence is stated in words and not only drawn; measured at 390 in the same capture S8 reads                                                                                                                                                                                                                                                                                                                                                                                                |

## Returns

The owner's rule, app chat 2026-12-15 18:11 EET: "المرتجع: بيرجّع الفلوس
والكمية بترجع للمخزون. إذا كانت بنفس حالتها (حالة سليمة)" — a return refunds the
money, and the quantity returns to stock only if the item came back sound.

The condition is a property of the returned LINE (`return_items.condition`), not of
the branch. The branch-wide switch that used to decide it
(`settings.returned_stock_to_active`) is inert since `20261218000100`. Rows below were
measured on the returns-condition change, which is committed as
`supabase/migrations/20261218000100_return_item_condition.sql`; the rows were first
measured with the change applied to `1172f00`, before it landed. Falsifier:
`ls supabase/migrations/20261218000100_return_item_condition.sql`.

| #   | Requirement                                                                                    | Status         | Evidence                                                                                                                                                                                                                                                                 |
| --- | ---------------------------------------------------------------------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| R1  | A sound return restocks sellable, and the unit sells again                                     | **pass**       | `test_sound_return_restocks_and_the_unit_sells_again`: 10 received, 3 sold, 2 returned sound; batch 7 -> 9 with `held_quantity` 0, cache 9, then a further sale takes it to 8. `return_items.stock_disposition = restocked`                                              |
| R2  | A damaged return never becomes sellable, and cannot be sold                                    | **pass**       | `test_damaged_return_refunds_the_same_money_and_never_sells`: the units are inside the lot's count and inside the hold (`quantity` 10, `held_quantity` 2, `damaged_quantity` 2), cache 8; a sale of 9 is refused `E-STK-001`. `stock_disposition = damaged_not_sellable` |
| R3  | The refund is the same whether the item came back sound or damaged                             | **pass**       | same test: two identical 2-unit sales returned in the two conditions both credit `40.00`                                                                                                                                                                                 |
| R4  | The count agrees with its movements in both cases                                              | **pass**       | both tests assert `SUM(stock_movements.quantity_delta) = medication_batches.quantity` and `drift_check` returns no rows                                                                                                                                                  |
| R5  | `release_hold` cannot put a damaged unit back on the shelf                                     | **pass**       | `test_release_hold_cannot_put_a_damaged_unit_on_the_shelf`: 422 `E-VAL-001`, hold unchanged, cache unchanged                                                                                                                                                             |
| R6  | The branch switch cannot override the line's condition                                         | **pass**       | `test_branch_setting_cannot_restock_a_damaged_return`: with `returned_stock_to_active` true, a damaged return still leaves the cache at the pre-return figure                                                                                                            |
| R7  | One sale line can come back sound and damaged in one return                                    | **pass**       | `test_one_line_come_back_sound_and_damaged`: 2 sound + 1 damaged on a 3-unit line, one credit note of `60.00`, two `return_items` rows with different dispositions, and a further return of that line is refused                                                         |
| R8  | A caller that cannot state the condition holds the units instead of guessing                   | **pass**       | `test_unrecorded_return_is_held_and_releasable`: `held_for_inspection`, not sellable, and a pharmacist's release makes it sellable                                                                                                                                       |
| R9  | The screen states the condition on each line, sound preselected, and names the effect on stock | **unverified** | implemented in `apps/web/src/app/(app)/returns/page.tsx` (two-state control per returnable line, effect sentence beneath it, condition in the request body); no capture at 390 or 1440 has been taken, so this line is not a pass                                        |

## Interaction alerts

The clinical half is the owner's rule (app chat 2026-12-15 18:11 EET: only pairs a
licensed pharmacist has signed may alert; /memory/knowledge/decisions/pharmaos-catalog-interactions-sourcing.md).
The half about how the screen speaks is the product decision that the shipped claim
must match what ships, recorded in the interaction-claim workstream.

| #   | Requirement                                                                                       | Status         | Evidence                                                                                                                                                                                                        |
| --- | ------------------------------------------------------------------------------------------------- | -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | A pair no pharmacist has signed never alerts                                                      | **unverified** | ddi_service.py:1-8 consumes clinically approved rows for production alerts and treats source rows as evidence, never as approval; no page measurement                                                           |
| D2  | Missing or unreviewed data says the check could not be made, never that there are no interactions | **unverified** | ddi-claim.ts:30-54 renders `dataset_unattested` and `check_failed_or_incomplete` in a warning tone, and renders the "no approved interactions" line green only when `review_verified`; not measured on the page |
| D3  | An alert count is not labelled approved unless a human stands behind the pairs                    | **unverified** | `ddiAlertsLabelKey(reviewVerified)` (ddi-claim.ts:58)                                                                                                                                                           |

## A sale survives the screen

The owner's decision on tabs, 2026-12-14 EET, in his own scene: a missing item, a
detour to the prescription, and the sale gone (/memory/knowledge/decisions/pharmaos-ui-pharma-sync-structure.md);
plan item 4.

| #   | Requirement                                                                                                 | Status         | Evidence                                                                                                                  |
| --- | ----------------------------------------------------------------------------------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------- |
| T1  | Reloading mid-sale returns every line with the same quantities and the same total                           | **unverified** | apps/web/src/lib/cart-persistence.ts is the format and cart-restore.ts the restore; unit tests exist, no page measurement |
| T2  | Opening another screen and coming back does not lose the sale                                               | **unverified** | the cart lives outside the page component; not measured                                                                   |
| T3  | A cart older than a week, or one written by a build this one does not know, is ignored rather than restored | **unverified** | cart-persistence.ts:1-25                                                                                                  |

## Shell and performance

| #   | Requirement                                              | 390      | 1440     | Evidence                                                                                           |
| --- | -------------------------------------------------------- | -------- | -------- | -------------------------------------------------------------------------------------------------- |
| SH1 | The shell does not re-render a hidden strip continuously | **pass** | **pass** | body-wide mutations 50,119 → 9 at 390 and 9 → 9 at 1440; inside live regions 1 in both (`a28b8e1`) |

## Gates

These rows were re-run on 2026-12-16 with `apps/web/scripts/gate.mjs`, which spawns
each gate and captures that gate's own exit status. The loop it replaces read the
exit code of `tail`, so it could not fail: every green produced by it is void, and
the rows below are the re-run, not a re-stamp. A commit whose gate set did not yet
include a script is named in the row rather than assumed.

| Gate           | a28b8e1        | d538caf        | 4000260        | 1219753        | b4b6244        | 6f96e19        |
| -------------- | -------------- | -------------- | -------------- | -------------- | -------------- | -------------- |
| typecheck      | pass           | pass           | pass           | pass           | pass           | pass           |
| check:i18n     | pass           | pass           | pass           | pass           | pass           | pass           |
| check:design   | pass           | pass           | pass           | pass           | **fail**       | pass           |
| check:tokens   | pass           | pass           | pass           | pass           | pass           | pass           |
| check:tables   | pass           | pass           | pass           | pass           | pass           | pass           |
| check:fields   | pass           | pass           | pass           | pass           | pass           | pass           |
| check:labels   | pass           | pass           | pass           | pass           | pass           | pass           |
| check:leading  | pass           | pass           | pass           | pass           | pass           | pass           |
| check:contrast | pass           | pass           | pass           | pass           | pass           | pass           |
| lint           | pass, 0 errors | pass, 0 errors | pass, 0 errors | pass, 0 errors | pass, 0 errors | pass, 0 errors |
| test           | pass           | pass           | pass           | pass           | pass           | pass           |

Two facts sit beside this table and neither is in it.

The first is the set. The runner on the current tree (`apps/web/scripts/gate.mjs`) runs
fourteen `check:` scripts plus `typecheck`, `lint` and `test`. This table has eleven gate
rows, so the gates added after it was written have no row, and `check:money` is named in
`check:all` (`apps/web/package.json:18`) and in neither the table nor the runner.
Falsifier: `grep -c "^  'check:" apps/web/scripts/gate.mjs` against the number of gate
rows below; today that is 14 against 11.

The second is the workflow. No workflow ran `check:all`, and until this week none ran any
of the design gates: `ci.yml` ran `typecheck`, `lint`, `check:i18n`, `test` and the
icon-side check, and the twelve ratcheted gates were run by hand or not at all. A rule
enforced by a gate that nothing invokes is a sentence, not a guard. Falsifier:
`grep -rn "check:all" .github/workflows/` returns no invocation.

| Gate                                                                                                                                                                   | Where it is named now                                                |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| typecheck, lint, test, check:i18n                                                                                                                                      | `ci.yml`, every push                                                 |
| check:icons                                                                                                                                                            | `ci.yml`, inside the bundle step                                     |
| check:labels                                                                                                                                                           | the bundle step, added with the design-gates wiring                  |
| check:design, check:colour, check:direction, check:states, check:format, check:bidi-isolation, check:tokens, check:tables, check:fields, check:leading, check:contrast | the design-gates step added to `ci.yml`                              |
| check:money                                                                                                                                                            | `check:all` only; in no runner and no workflow until the same wiring |

The columns above are also a record at `a28b8e1` through `6f96e19`, not a statement about
the current tree. By this document's own rule, a pass at an old commit is not a pass at
HEAD. Falsifier: `git diff --name-only 6f96e19..HEAD -- apps/web` is not empty.

On `d0dbf05af`, the first run of all twelve together found the set improving on four gates and
regressing on one: 24 literal colours, 14 screen-state findings, 17 formatting hits, 0 bare
money renders and 0 unisolated numeric runs, all better than `0bee8a85`; and physical direction
9 hits in 3 files where the ratchet allows 0, against 0 on `0bee8a85`. Three of those nine are
in `apps/web/src/app/(app)/catalog/page.tsx` and are real; six were in `.hillclimb/`, which is
measurement tooling rather than interface, and the scanner now excludes it with that reason and
the condition that the exclusion is wrong if a screen is ever built there. A gate set that is
mostly improving is exactly when a regression in one is easiest to miss, which is why the step
runs all twelve rather than the ones a diff touched.

### A green build is not evidence that types are unchecked

`next build` runs TypeScript after it compiles, and stops with "Failed to type check" when
there is an error: measured on a tree where two type errors did exactly that. So a green
build is evidence that the types passed on that tree, not that the check exists, and a red
build is evidence about the types rather than about the build. The two are read together -
`typecheck` names the file and the line, `build` says the bundle exists - and neither
replaces the other.

### Python lint, which nothing runs

`ruff check src tests ../../tools/catalog-egypt`, run from `apps/api`, is the project's
own lint command and it is on no push path. On the current tree it reports 224 findings:
118 E501, 51 F811 (a name defined twice in one module), 19 I001, 18 F401, and a tail of S
and E rules; 55 are auto-fixable.

The four files the half-piastre rounding patch touches carry 9 of them, none on a line
that patch adds: `eta_adapter.py` line 116 (S105, a `token` constant), 208, 397 and 404
(E501), 237 (S101, an assert), and `tests/test_eta_line_arithmetic.py` lines 11, 13, 16
and 59 (E501 in the module docstring). They are listed rather than fixed: a lint gate
that arrives with 224 findings is a gate people learn to skip, and the fix belongs to
whoever owns each file.

51 of the 224 are F811, and that class is not style: a name defined twice in one module
means the second definition silently wins, so the reader sees two functions and the
interpreter runs one. It is the same species as a duplicate key in a dictionary literal,
which this product already treats as a defect rather than a preference. The 51 are spread
across the test files and a handful of services, and they are counted separately in the
gate's report rather than folded into the total.

The count is now recorded rather than fixed. `tools/lint-rules/ruff.ratchet.json` holds the
total, the date, the commit, the command and the ruff version, and
`tools/lint-rules/check_ruff.py --ratchet` fails when the total rises. The number may only
fall, and a fix writes the new number back in the same commit.

**The baseline is 370, measured on the union tip `ebbb52fbe`** - the tree that ships, not
the tree the gate was written in - by the release lane, with the project's own command and
ruff 0.15.21. On `0bee8a85` the same command gives 231, and 232 here with ruff 0.17.8; the
four biggest codes agree on that tree (106 E501, 51 F811, 20 I001, 18 F401), so the
instruments agree and the one-finding gap is the version. A ratchet taken on one tree and
applied to another reports that tree's pre-existing findings as new: baselined at the 232
measured here, the shipping tree would have shown 138 of its own findings as new defects on
the first run, which is how a ratchet gets switched off and never switched back on.

No per-file map is recorded yet, so the total is the rule until `--write-ratchet` is run on
the shipping tree; that run also records the per-file counts, which is when the gate starts
naming the file rather than the count. A version mismatch is printed by the gate, not
guessed at.

Falsifier: `cd apps/api && ruff check src tests ../../tools/catalog-egypt | tail -1`, and
`python tools/lint-rules/check_ruff.py --ratchet tools/lint-rules/ruff.ratchet.json`.

`b4b6244` is red on check:design and stays red in this table: `arbitrary-value 247
in 49 files (ceiling 246)`, one over, because that commit added `min-h-[72px]`. It
is fixed in `9b9733e` by using the spacing scale (`min-h-18`, the same 72px), not
by raising the ceiling. The claim "all eleven green at b4b6244" was reported before
the runner existed and was wrong.

### A red gate names the key, not the reason

`check:i18n` reports `used but undefined key: X`. On 2026-12-19 that output was read as one
key missing from both dictionaries; the truth was six other things - three keys present in
Arabic and absent in English, and three Arabic strings carrying a dash where the checker
requires a comma - and the named key was defined on both sides and resolved at its call
site. Three causes, three different fixes, one message. The output is a pointer to the file
rather than a diagnosis, so the file is read before a red is routed to anyone.

## What a green means

Both rows below were learned on 2026-12-18, and neither is about the code. They are
about the instrument that reports on the code, which is why they sit after the gate
table rather than inside a page's section.

| #   | Requirement                                                                                         | Status     | Evidence                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| --- | --------------------------------------------------------------------------------------------------- | ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| M1  | A result names the tree it ran on, and the tree it names is the product                             | **absent** | Counter-example, and the reason the row exists: tonight a suite reported green while its manifest listed 282 files and the tree held 289 - the seven missing were every test file written that day, so the run contained none of the work. Separately a certification ran on a guards branch and its count was read as a statement about the product. A count is only about the tree it ran on.                                                           |
| M2  | A row is read by column name, never by position                                                     | **absent** | Counter-example: a Postgres DETAIL tuple was read as (quantity, held_quantity) when the table's column order puts purchase_price, supplier_id and status between them and held_quantity second from last. The misread turned a correct prediction into a wrong one and cost an hour. An instrument read positionally is an instrument that lies.                                                                                                          |
| M3  | A durability claim is read on a second connection, after the request returns                        | **absent** | A refresh inside the request's own session cannot tell committed from still-in-the-session, which is exactly the difference a service that flushes and a boundary that commits are supposed to make. Counter-example, from tonight: the write-off proofs refreshed the lot in-session, so they would have passed whether `settle` committed or only flushed. Raised by the audit lane, whose own tree had no `settle` to stand in for it.                 |
| M4  | A proof covers the lines it ran, and a merge changes lines without anyone deciding they should      | **absent** | Counter-example: `session.commit()` became `settle(session)` in both write-off functions while everything else stayed byte-identical to the copy that was proved, so the one line the proof did not cover was the one that changed. A merge is a decision about lines nobody reviewed individually. Raised by the audit lane.                                                                                                                             |
| M5  | A boot that raises tamper writes its reasons to the log, not only to a table a pharmacy cannot read | **pass**   | `test_the_reasons_for_a_tamper_boot_are_in_the_log`: a wiped store raises tamper and the log carries one warning naming `rollback_detected:fake:wiped`. FAILS on the tree without `flag-persisted-with-its-reason` (the incidents were never logged), passes with it. Counter-example, and the reason the row exists: a device came back flagged with zero rows in `license_clock_events` and no log line, so nothing a support call could read said why. |

The table above lists eleven gates. `apps/web/scripts/gate.mjs` on 58f5b2e5 runs fourteen
(adding `check:colour`, `check:direction`, `check:states`, `check:format`, `check:bidi-isolation`
and `check:icons`), and `check:money` is named in `package.json` `check:all` but not in
`gate.mjs`. At the merge tip 0bee8a85 the runner is the same fourteen: none of the eight gates
the design-guards work added to a runner on another branch on 2026-12-18 (money, register,
manifest, statecolour, weights, focus, primitives, dateformat) is in it. So this table does not
say the tip passed those gates, and the tip was certified without asking them: a gate that passes
because the runner never asked it.
Falsifier, one line each: `grep -c "^  'check:" apps/web/scripts/gate.mjs` against the number of
gate rows above (they must be equal); and
`grep -cE "check:(money|register|manifest|statecolour|weights|focus|primitives|dateformat)" apps/web/scripts/gate.mjs`,
which is 0 on this branch and must equal 8 before the tip is called certified. Until the columns
are re-run the rows above say what eleven gates did, not what the runner does.

## Licence recovery: a tamper flag a pharmacy can clear, and that stays cleared

Added 2026-12-18. These rows are instances of the sentence at the top: a flag that no record
explains, or a clearance the next boot undoes, presents a cause as unknown or as gone. Every row
names the test that fails without the change. A row marked **coverage** has a test of new
behaviour that could not run before, so it is not a before/after proof.

| #    | Requirement                                                                                                                                                                                                        | Status             | Evidence                                                                                                                                                                                                                                                                  |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| LR1  | A flagged row turns a clean status into tamper, and nothing turns tamper back into clean by reading                                                                                                                | **pass**           | `tests/licensing/test_license_status_reads_the_live_flag.py`; falsifier `pytest tests/licensing/test_license_status_reads_the_live_flag.py`                                                                                                                               |
| LR2  | A keyless device that is flagged reports tamper, and keeps the key_lost fact                                                                                                                                       | **pass**           | `tests/licensing/test_key_lost_does_not_hide_a_tamper.py`                                                                                                                                                                                                                 |
| LR3  | A flagged device can authenticate, and the confined-login payload carries a code that exists                                                                                                                       | **pass**           | `tests/licensing/test_login_confinement_payload.py` (body-asserting; the defect was a 500)                                                                                                                                                                                |
| LR4  | A flag is persisted only together with the event that explains it, including when chain verification fails                                                                                                         | **pass**           | `tests/licensing/test_flag_is_persisted_with_its_reason.py`: three of four fail on the tree without the change (chain damaged, append failing, ten boots on a standing flag); the fourth (a re-raise after a clearance is recorded again) passes both ways and is a guard |
| LR5  | A boot that raises tamper writes its reasons to the log, not only to a table a pharmacy cannot read                                                                                                                | **pass**           | see M5                                                                                                                                                                                                                                                                    |
| LR6  | A clearance survives the next boot when a store was wiped                                                                                                                                                          | **pass**           | `test_a_clearance_survives_the_next_boot_when_a_store_was_wiped` in `tests/licensing/test_clear_looks_at_the_cause.py`: fails without the change (next boot tamper, `fake:wiped`)                                                                                         |
| LR7  | The clear refuses, naming the cause in its own field, while the chain fails verification, a store is ahead of the chain, a store is corrupt, or the key cannot be reached; nothing changes                         | **pass, coverage** | same file; refusal causes `chain`, `store_ahead_of_chain`, `store_corrupt`, `key_unavailable`                                                                                                                                                                             |
| LR8  | Accepting a damaged history is its own act: own password, written reason, the first bad entry typed back; it records the failing entry, why it failed and the range accepted; it does not clear the flag           | **pass, coverage** | same file, and `tests/test_license_accept_damaged_history_http.py` through the app (session, CSRF, audit read back; the route test was shown to fail when `enforce_csrf` was removed)                                                                                     |
| LR9  | A restored older backup can be accepted on the pharmacy's own authority, which reseals the stores and records both heads and how many entries are not in the database; a corrupt store cannot be accepted this way | **pass, coverage** | `test_accepting_a_restored_history_reseals_the_store_and_records_both_heads` and `test_a_corrupt_store_is_not_accepted_here_and_nothing_changes`; four mutations were each killed (no reseal, no confirmation, corrupt accepted, no CSRF)                                 |
| LR10 | The login form asks for the session the licence screen tells the user to make                                                                                                                                      | **unverified**     | landed as `fix(web)` in the merge; the falsifier is the web test that commit added, not read yet                                                                                                                                                                          |
| LR11 | The installed API runs as the same Windows account that activated, so the HKCU registry store is not read as wiped                                                                                                 | **unverified**     | not measured: the installer says the API runs as the daily user, nobody has checked an installed machine. Falsifier: on an installed machine, the account named by `tasklist /v` for the API process equals the account that activated                                    |

## Open, and why

- **L9 is fixed, and it cost 32px a row at 390.** The cue cannot join the name
  line there (32px free against 121 needed), so the name cell reserves the cue's
  line: every cart row at 390 is 195px at rest instead of 163. In exchange the cue
  moves nothing. The reserve is asserted: S14 fails if the cue outgrows it.
- **The blocking notice still reflows the page when it appears** (S10's numbers
  above), and that is a written decision, not an oversight: a transient cue must
  not move anything, a change of state may. Reserving the notice's 42px would not
  even fix the press, because the pressed row grows 22px more on its own.
- The A/B control probe is a probe, not yet a permanent pack check, so a future
  capture cannot fail on it without someone running it.
- The tab walk does not yet print a row index or count tabbable rather than
  focusable, and row rects do not yet include the 12px border-spacing.
- S2's assertion counts panel children rather than result buttons.
- The S3 scroll-0 and card-at-end pair is shot at `1219753`; the full re-shoot
  across every state is still owed.
- The counted-noun sweep is a copy list, not a sweep: 17 keys that take
  `{count}`, two of them wrong today (`alerts.msg.missing_location`,
  `parked.line_count`), listed in the round-2 document.

## Shift close: a written reason for a cash difference (E-CSH-007)

The owner accepted the twelve proposals on 2026-12-14 23:50 EET with «خلاص ضيف كل
حاجة بالصور», including cash reconciliation with a written reason for any difference
(/memory/knowledge/decisions/pharmaos-ui-pharma-sync-structure.md). This is the one
criterion that rule needs, and it sits in its own section so it can land without
touching a table another patch owns.

| #   | Requirement                                                                                                                                                                                                                                                                                                                                       | Status         | Evidence                                                                                                                                                                                                                                                                                                                                                                                    |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| C5  | A shift close whose counted cash differs from the expected amount is refused when the reason is blank; the refusal says whether the drawer is short or over, by how much, and that a reason is required; nothing is frozen, so the session stays open and the count is still there to explain; and a zero difference closes with no reason at all | **unverified** | `cashier_service.close_session` raises E-CSH-007 before anything is frozen, with `details {direction, amount}` (cashier_service.py:522-531) rendered as "الدرج ناقص {amount}" / "الدرج زايد {amount}"; `apps/api/tests/test_cashier_close_reason.py` asserts the refusal, that the session and the count survive it, and that a zero difference needs no reason. The screen is not measured |

## Purchase returns

The gap this closes: the supplier ledger could hold a purchase invoice, a payment and
an opening balance, so what the pharmacy owed its distributor could only grow and only
a payment could bring it down. A pharmacy that handed a crate of expired stock back
carried a debt it did not have, and nothing in the product disagreed.

| #   | Requirement                                                                                                 | Status         | Evidence                                                                                                                                                                                                                                                                                                                                                                                         |
| --- | ----------------------------------------------------------------------------------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| PR1 | A posted purchase return reduces what we owe the distributor by exactly the value returned, once            | **pass**       | `test_a_draft_moves_nothing_and_posting_moves_both_books`: 50.00 owed, 4 units at 5.00 returned, 30.00 owed afterwards. The return is its own negative `supplier_ledger_entries` row of type `purchase_return`, so the payable stays SUM(amount) and nothing touches the invoice or the order - which is why it cannot count twice                                                               |
| PR2 | A draft moves nothing: not the shelf, not the ledger                                                        | **pass**       | same test: the batch still reads 10.000 and the payable still 50.00 while the document is a draft                                                                                                                                                                                                                                                                                                |
| PR3 | Posting takes the units out of the batch and the money out of the payable together, and cannot happen twice | **pass**       | batch 10 -> 6 with a `return_out` movement of -4.000, and `SUM(quantity_delta)` equals the stored count; a second post raises E-VAL-001 and neither book moves                                                                                                                                                                                                                                   |
| PR4 | A line cannot take more than the lot holds, and the refusal says how much there is                          | **pass**       | E-STK-001 with `on_hand` in the details, and the document stays a draft to correct rather than being clamped                                                                                                                                                                                                                                                                                     |
| PR5 | A return worth more than we owe leaves the supplier in credit rather than being refused                     | **pass**       | payable -30.00 after a 6-unit return against nothing owed; a supplier in credit is real and storable, the same rule the opening-balance work keeps                                                                                                                                                                                                                                               |
| PR6 | The screen says what a draft is and what posting does, and only a user who may manage purchases can post    | **unverified** | apps/web/src/app/(app)/purchases/returns/page.tsx, gated on `purchases.create`, with the draft hint under the form; no capture at 390 or 1440 has been taken, so this line is not a pass. Its draft form takes ONE line per document by decision, not by oversight: the API and the service take many lines and post them in one transaction, and a batch picker per line is a screen of its own |

## The six screens, scored

One row per screen being judged. Empty on purpose: a row is filled from the seat's own
report, with the pack it scored and the date, because an empty row is honest where an
invented one is not. A screen whose row is empty has no verdict in this document,
whatever a lane says in a message.

| Screen    | Seat | Date | Pack | Score per criterion | Verdict |
| --------- | ---- | ---- | ---- | ------------------- | ------- |
| POS       |      |      |      |                     |         |
| Variance  |      |      |      |                     |         |
| Catalogue |      |      |      |                     |         |
| Reports   |      |      |      |                     |         |
| Settings  |      |      |      |                     |         |
| Inventory |      |      |      |                     |         |

Falsifier: every row above whose Seat cell is empty is a screen this checklist does not
yet score. At the time of writing that is all six.
