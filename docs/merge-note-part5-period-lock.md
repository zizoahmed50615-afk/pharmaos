# Merge note: `part5-period-lock` (for the writer)

**Branch:** `part5-period-lock`. The code as measured is `dbab112`: every commit after it on this
branch is documentation or the evidence record, and no test and no app file moves after `dbab112`.
**Base:** `plan-execution` `9fba6da`. `git merge-tree` against the integration tip: no conflicts.
**Merge, do not cherry-pick**. See the migration note at the end.

## What it carries

- **Part 3**, all ten rows: one tax number read by the Z, the bundle and the receipt; the bundle on
  `business_day`; refunds as a named line; the cancellation-after-close settlement; the six-table
  money guard; the closed-day expense lock; the posting rules in one place with one export format;
  the tax report split by rate; the oversell rule. Proofs: `test_one_tax_number.py`,
  `test_the_bundle_reads_the_business_day.py`, `test_a_cancellation_after_the_close_is_a_settlement.py`,
  `test_the_six_money_tables_are_append_only.py`, `test_a_closed_day_takes_no_expense.py`,
  `test_input_vat_is_captured.py`.
- **Part 10**, the launch gate and its evidence producer, with tonight's five instrument fixes: the
  passed list re-derived from the junit, `measured_at` read from the inner `<testsuite>`, a freshness
  check that asks whether the CODE moved (not whether the shas match), a proof file that contributed
  no testcase refused by name, and an undated record refused.
- **5.3**, the period lock and its screen: `accounting_periods`, `period_service`, the close/reopen
  endpoints, and the screen that leads with the months nobody signed.
- **The two down files** the Part 3 landing needs, each refusing with a row count rather than
  destroying money rows.
- **`20261230001000`**, the migration that carries the cash_movements guard to the databases the
  edited `20261230000100` never reached.

## Migration numbers this branch takes

- `20261230000100_six_money_tables_take_the_guard.sql` (a RENAME of the file integration carries)
- `20261230000200_a_cancellation_after_the_close_is_a_settlement.sql`
- `20261230000400_a_closed_period_takes_no_expense.sql`
- `20261230001000_the_guard_reaches_the_databases_the_edit_missed.sql`

**Merge, do not cherry-pick.** `000100` is a rename: a merge is clean, but a cherry-pick leaves both
files and `check-migration-ids` names mine as the duplicate.

## After the merge, in this order

1. `python apps/api/scripts/record_launch_evidence.py --part 3 --part 5 --part 10`
2. `git add evidence/launch && git commit` - the record only, and nothing else in that commit (see
   the rule below). The gate accepts an evidence-only commit as still describing the tree.
3. `python apps/api/scripts/launch_gate.py` - read the rows, not the last line.
4. `test_the_six_money_tables_are_append_only.py` and `test_response_key_audit_cycle.py`, because both
   read the migration and the router.

If the gate drops a part to NOT MEASURED after step 2, the code moved after recording: go back to 1.
Do not edit the record to make it pass: the gate re-derives the passed list from the junit and a
name with no passing testcase is RED, not green.

## The record commit carries the record and nothing else, ever

A standing rule for every commit that touches `evidence/launch/**`, not a step to perform once. The
freshness check asks whether anything outside `evidence/launch/**` moved since `measured_at`, and a
**document is a move**. This branch learned it the hard way: one commit carried the record and this
note together and dropped parts 3, 5 and 10 to NOT MEASURED, because a `.md` file under `docs/`
counted as the tree changing. The check was right. The record describes a tree, and if the tree moved
the record is stale.

So prose commits and record commits never travel together. Land the documentation first, then record,
then commit the record alone. If a row reads NOT MEASURED and the last commit was not the record by
itself, that is why: re-record and commit again, rather than widening the exclusion.

## Part 2 reads RED, and that is correct

`PROOFS["2"]` now names `tests/test_setup_import_path.py` first, which lives on
`part2-install-import`. Until that branch merges, part 2 is RED for a missing proof. That is the
intended state: the four tests it had before were near the exit condition, not on it, and a row
green off the wrong four is the defect the gate exists to catch. Do not satisfy it by dropping the
name.

## State at the time of writing

Parts 3, 5 and 10 GREEN on evidence recorded at `dbab112`. Part 2 NOT MEASURED (missing proof, see
above). Parts 1, 4, 7, 8, 11-14 unbound. Part 0 and 6 BLOCKED BY OWNER. Part 9 NOT A GATE by the
plan's own decision.
