# The API gate scan: what the record says, what the sweeps said, and the one number this row is waiting for

Written 30 Dec 2026, 01:25 EET, by the Part 0 lane, from the GitHub API and from `api-gate-record` as they
stood at that minute. Nothing here was measured for this document. One line in it is deliberately empty -
the closing line of a sweep on the commit that will land - and the document says exactly what will fill it.

Task 0.1 of the plan asks for the scan on the tip, recorded as it came out: how much of how much was
measured, and the verdict written with the number.

**Status: closed by the run, with a red verdict.** The sweep measured 220 of 220 chunks on `9fba6da` and
ten of them failed; section 4 carries its own line. And one correction to the record: commit `8f98a4b` on
`plan-execution` is titled "part 0 - eight tasks", which counts this row as closed before any sweep had
spoken. Its body says the scan document follows in its own commit, which is true, and the subject is what a
register or a summary quotes. This document is that commit, and this paragraph is the correction: the row
closes when the run speaks, and it closed red.

## 1. The record, as measured - and the record we destroyed ourselves

At 01:25 EET the ref held one certificate and two claims:

| path on the ref                                                    | what it was                                                       |
| ------------------------------------------------------------------ | ----------------------------------------------------------------- |
| `gate-verdicts/2cc4cc87595786a585ddbf8f4be14fa45556ac5c.green.txt` | a full green sweep of `2cc4cc87`, recorded 2026-12-29T21:12:46Z   |
| `gate-claims/8efdf95fe44c37925603d2b7511809ce19c743b9.claim.txt`   | a claim: a run started on that sha and had not produced a verdict |
| `gate-claims/d4f08aa40c13348c334ad8db307ccbe33df3fc07.claim.txt`   | the same, for a later sha                                         |

Its own closing line, from that copy:

    api gate: COMPLETE - 217 of 217 chunks pass
    api gate: chunk 1 (tests/test_catalog_io.py) was measured OUTSIDE the sweep - 45 of 45 passed in 106s

At 00:55 EET all three were gone, and nothing about the tree caused it. **Our own carry-back step destroyed
them.** It committed on top of the run's checkout and force-pushed that tree to the ref, so the ref's tip
became a 3,103-file copy of the checkout and every record written before it was deleted. A verdict about a
commit replaced the archive of every commit before it. Fixed in `4901dc3`: both carry-back steps build the
tree on the ref's own tip and add one path, so a verdict adds a file instead of replacing the ref.

Two consequences, neither flattering:

- the certificate for `2cc4cc87` is not recoverable except by sweeping `2cc4cc87` again, which is not being
  done. Forty-five minutes to restore a record of an old `main` is worse spent than on the landing sweep, and
  a certificate on the new tip is what the launch gate reads;
- and **before tonight there was no certificate for the work branch at all.** The only certificate this
  repository ever produced was for `main`, so what was lost is a record of a tree nobody is landing.

## 2. This repository's gate runs, as the API reported them

Seventeen runs of `gate-image.yml` exist in this repository, and the shape of them is the row's real subject:

| conclusion | count | which                                                                                                                                                           |
| ---------- | ----: | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| success    |     3 | 52579761378 (d9189743), 52603037398 (f15095fe), 52608462834 (2cc4cc87)                                                                                          |
| failure    |    10 | nine from the afternoon of 29 December, plus 52635715725 (d4f08aa) - the first completed sweep since 26 December, red at 209 green / 10 red / 220 of 220 chunks |
| cancelled  |     2 | 52635011202 (8f98a4b) and 52634385715 (8efdf95), cancelled on purpose because each measured a sha two commits behind the landing one                            |
| in flight  |     2 | 52636159023 (9fba6da, plan-execution) and 52641915592 (5e2ef4d, integration)                                                                                    |

Three greens in seventeen runs, and the three are the last three completed runs before tonight: the nine
reds are all from the afternoon of 29 December, before the carry-back step existed, so most of them are red
sweeps that could not write their own verdict. That is the number the plan's row was written against, and it
is not a number about the code.

## 3. The plan's "23 December certificate against 30 runs" is about a repository that no longer exists

The plan's row cites a certificate of 23 December against thirty runs. Neither number can be checked in this
repository: it has fifteen gate runs, and the oldest is 29 December. The certificate of 23 December, and the
thirty runs around it, belong to the repository this one was snapshotted from, which is closed. Any reader
who carries the plan's number forward as a fact about `pharmaos` is quoting a repository nobody can fetch.
This is the same correction `docs/baseline-2cc4cc87.md` already makes about the programme's `feat/design`
branch, arriving from the other side.

## 4. The sweep on the landing commit: what it said

The sweep ran on `plan-execution@9fba6da0370981d9cbed7f15c559f916063f7065` - the tip the writer landed, not
any sha this lane happened to hold, because a verdict about a commit nobody lands is forty-five minutes of
nothing. Two earlier sweeps were cancelled for that reason and are recorded as cancelled, not as red:
52634385715 measured `8efdf95` after two later commits had replaced it, and 52635011202 was still queued
behind it for `8f98a4b`, which the writer then fast-forwarded past.

Run 52636159023, dispatched 2026-12-29T23:23:18Z, verdict written 2026-12-30T00:09:57Z. Its own closing
line, copied from the run's log:

    api gate: 209 green, 10 red, 0 retryable, 0 excluded, 1 measured outside the sweep, 220 of 220 chunks with a result, 11 chunk(s) needed more than one attempt, 231 attempts total: chunk(s) 41, 56, 79, 95, 99, 101, 122, 126, 154, 169, 183 - a retry is a repair, not a proof

and, before any chunk ran, a pre-check that stopped the first attempt:

    FAIL  api gate: apps/web/harness/api-contract.json does not match the declared response shapes

So: **220 of 220 chunks measured, 209 green, 10 red, 1 measured outside the sweep** (chunk 1,
`tests/test_catalog_io.py`, 45 of 45 passed in 106s). The verdict is red, and the record on the ref says so
in its second line: `gate-verdicts/9fba6da....txt`, "verdict: red".

The ten red chunks and the tests that failed:

| chunk | test that failed                                                                                                                                                                                                                                                |
| ----: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
|    41 | `test_branch_isolation.py::test_every_entity_path_id_is_registered`                                                                                                                                                                                             |
|    56 | `test_critical_path_journey.py::test_a_refund_after_the_drawer_closed_is_attributed_to_that_drawer`                                                                                                                                                             |
|    79 | `test_ereceipt_reason_codes.py::test_every_sentence_renders_with_its_own_parameters`                                                                                                                                                                            |
|    95 | `test_first_run_readiness.py::test_the_whole_first_run_ends_on_a_verified_ready_state`                                                                                                                                                                          |
|    99 | `test_harness_contract.py::test_the_exported_contract_is_not_stale`                                                                                                                                                                                             |
|   101 | `test_import_stock_population.py::test_nothing_in_the_tree_but_the_purge_reads_demo_stock`                                                                                                                                                                      |
|   122 | `test_no_naive_today.py::test_no_test_computes_its_own_today_beyond_the_recorded_backlog`                                                                                                                                                                       |
|   126 | `test_order_totality.py::test_no_query_orders_by_a_timestamp_without_a_tiebreak`                                                                                                                                                                                |
|   154 | `test_query_plans.py::test_movement_report_scan_is_index_backed`, `::test_expiry_waste_scan_is_index_backed`                                                                                                                                                    |
|   169 | `test_response_key_audit_cycle.py::test_a_payload_that_refers_to_itself_is_read_not_followed_for_ever`, `test_response_model_keys.py::test_no_model_drops_a_key_its_handler_produces`, `::test_a_route_with_a_named_boundary_says_what_the_walk_could_not_read` |
|   183 | `test_schema_parity.py::test_a_freshly_migrated_database_has_every_table_and_column_the_code_uses`                                                                                                                                                              |

Eleven failing tests across ten chunks. One red from the previous sweep is gone: `test_restore_role_provisioning.py`
(chunk 171) failed on `d4f08aa` and passed here, so the tree is not standing still between sweeps.

**What this means for the row, and for the launch gate.** The row asked for the scan recorded as it came out,
and this is what came out: the tree has been measured, 220 of 220 chunks, and it is red. A green here is not
something a document can supply, and the launch gate cannot say «أطلق» over this tree until those ten chunks
are green on a sha that is the tip.

## 5. What this scan already proves about the instrument, independent of the sweep

Three defects made the gate's numbers unreadable, and all three are now fixed and measured:

1. **A concurrency group holds at most one pending run, and a new run entering it cancels the pending one -
   whatever `cancel-in-progress` says.** Measured on `plan-execution`: the register run for `8efdf95f`
   (52633529505) created no job at all between 23:06:25 and 23:12:38 and was cancelled when `a8bcd4be`
   entered the group; CI 52634697797 (`1eb32ba8`) was cancelled at 23:15:54 when `8f98a4b` was pushed, and
   CI 52634497753 (`a8bcd4be`) at 23:12:38 when `1eb32ba8` was pushed. Every group in `ci.yml` and
   `design-gates.yml` is now keyed by `github.sha` with `cancel-in-progress: false`, so no run can destroy
   another's verdict.
2. **A run whose own sentence said "THIS RUN MEASURED NOTHING" exited 0.** The register's last sentence job
   printed exactly that for `8efdf95f` and the run read success. It now exits 1, names the sha, and names
   what was not measured in one of three ways (superseded, no record, unreadable record).
3. **`gate_last_green.py --freshness`, the command in its own docstring, raised NameError.** `state` was
   bound only in the other branch, so the command printed its sentence and then died at line 709. Fixed,
   with a test that runs the command rather than the function.

4. **And a designed red, kept as the example.** The design run for `428bfb7` (52635713118) is red on
   purpose: the relevance job found that the tip had moved one second after that push, every quarter was
   skipped, and the sentence job failed with "THIS RUN MEASURED NOTHING". Before `7cae0a7` that same shape
   concluded success and was quoted as a green. A designed red is not a break - it is the fix working.

The gate's own reading machinery was therefore answering questions it could not answer. That is the state
this row started in, and it is the reason the plan puts this row before every other.
