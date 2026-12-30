# The API gate scan: what the record says, what the sweeps said, and the one number this row is waiting for

Written 30 Dec 2026, 01:25 EET, by the Part 0 lane, from the GitHub API and from `api-gate-record` as they
stood at that minute. Nothing here was measured for this document. One line in it is deliberately empty -
the closing line of a sweep on the commit that will land - and the document says exactly what will fill it.

Task 0.1 of the plan asks for the scan on the tip, recorded as it came out: how much of how much was
measured, and the verdict written with the number.

**Status: open until section 4 is filled by the run.** And one correction to the record: commit `8f98a4b` on
`plan-execution` is titled "part 0 - eight tasks", which counts this row as closed. Its body says the scan
document follows in its own commit, which is true, and the subject is what a register or a summary quotes.
This document is that commit, and this paragraph is the correction: **0.1 is not closed by a subject.**

## 1. The record, as measured

`refs/heads/api-gate-record` holds exactly one certificate and, at the time of writing, two claims:

| path on the ref                                                    | what it is                                                        |
| ------------------------------------------------------------------ | ----------------------------------------------------------------- |
| `gate-verdicts/2cc4cc87595786a585ddbf8f4be14fa45556ac5c.green.txt` | a full green sweep of `2cc4cc87`, recorded 2026-12-29T21:12:46Z   |
| `gate-claims/8efdf95fe44c37925603d2b7511809ce19c743b9.claim.txt`   | a claim: a run started on that sha and has not produced a verdict |
| `gate-claims/d4f08aa40c13348c334ad8db307ccbe33df3fc07.claim.txt`   | the same, for a later sha                                         |

The certificate's own lines:

    api gate: COMPLETE - 217 of 217 chunks pass
    api gate: chunk 1 (tests/test_catalog_io.py) was measured OUTSIDE the sweep - 45 of 45 passed in 106s

So the record's last completed verdict is 217 of 217 chunks on `2cc4cc87`, which is `main`'s tip. **The work
branch, `plan-execution`, has never carried a certificate.** Every green the branch has had has been one of
the other gates; the API gate's own answer for this branch has never existed.

## 2. This repository's gate runs, as the API reported them

Fifteen runs of `gate-image.yml` exist in this repository. Twelve have a conclusion and three do not:

| conclusion     | count | which                                                                                                               |
| -------------- | ----: | ------------------------------------------------------------------------------------------------------------------- |
| success        |     3 | 52579761378 (d9189743), 52603037398 (f15095fe), 52608462834 (2cc4cc87)                                              |
| failure        |     9 | 52543213153, 52550873134, 52553625838, 52554287896, 52564096113, 52564360967, 52573481409, 52588098420, 52596724487 |
| no verdict yet |     3 | 52634385715 (8efdf95, in progress), 52635011202 (8f98a4b, pending), 52635715725 (d4f08aa, in progress)              |

Twelve completed runs, three of them green: **the gate has produced a certificate on one run in four**, and
the three greens are the last three completed runs - the nine failures are all from the afternoon of
29 December, before the record-carry-back step existed. That is the number the plan's row was written
against, and it is not a number about the code: a red sweep there was mostly a run that could not write its
own verdict.

## 3. The plan's "23 December certificate against 30 runs" is about a repository that no longer exists

The plan's row cites a certificate of 23 December against thirty runs. Neither number can be checked in this
repository: it has fifteen gate runs, and the oldest is 29 December. The certificate of 23 December, and the
thirty runs around it, belong to the repository this one was snapshotted from, which is closed. Any reader
who carries the plan's number forward as a fact about `pharmaos` is quoting a repository nobody can fetch.
This is the same correction `docs/baseline-2cc4cc87.md` already makes about the programme's `feat/design`
branch, arriving from the other side.

## 4. The sweep on the landing commit: the number this row is waiting for

The sweep runs on the sha the writer landed, not on any sha this lane happened to hold, because a verdict
about a commit nobody lands is forty-five minutes of nothing. Two sweeps dispatched earlier in the night were
cancelled for that reason and are named in the record as cancelled, not as red: 52634385715 measured
`8efdf95`, which two later commits had replaced, and 52635011202 was still queued behind it for `8f98a4b`,
which the writer then fast-forwarded past. When the landing sweep returns, this section carries, verbatim and
from the run's own log:

    the run:             52636159023  (dispatched 2026-12-29T23:23:18Z, on plan-execution)
    the sha it measured: 9fba6da0370981d9cbed7f15c559f916063f7065  (the tip the writer landed:
                         428bfb7 fast-forwarded, its Part 1 inventory commit on top)
    the closing line:    209 green, 10 red, 220 of 220 chunks with a result
    how much of how much: 220 of 220 chunks, and the record names no chunk measured outside the sweep

Copied, not typed, from gate-verdicts/9fba6da0370981d9cbed7f15c559f916063f7065.txt on this ref, whose
header line reads: "Written 2026-12-30T00:09:57.209299+00:00 by the run that completed the sweep on this
commit: 209 green, 10 red, 220 of 220 chunks with a result." The record carries it as `verdict: red`, and
that is what this section carries: the sweep is red on 10 of 220 chunks, so row 0.1 is closed as a scan,
not as a pass.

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

The gate's own reading machinery was therefore answering questions it could not answer. That is the state
this row started in, and it is the reason the plan puts this row before every other.

## 6. An anchor has to exist before the clone, and a refusal is repaired by a re-run

Four measurements were lost in one evening to a rule nobody had written down, so it is written here.

**The anchor must exist before the run's clone.** `record_gate_verdict.py` reads the record ref in the
checkout the run made at its start. A tag pushed afterwards is invisible to that run for its whole life: it
will refuse to call the record sound because a verdict names a commit its clone cannot resolve, and it will
keep refusing however long it runs. Anchoring a sha whose branch is about to be deleted is therefore a step
that belongs BEFORE the sweep, not after the red.

**A re-run repairs a refusal ONLY while the sha is still the tip - measured, and it does not hold after.**
The hope was that a re-run replays the same log and publishes the verdict the recorder refused. On 30 December
2026 that was tried on the two refused runs, and both were refused again, earlier and for a different reason.
`POST .../jobs/{job_id}/rerun` is accepted (201, `run_attempt: 2`), the job re-executes from the start, and
its claim step says:

    SUPERSEDED  this run would have tested d995308d6801245a605f74cf1685469b25419876, which
    b5810d0a423c282fc3dce4443b16c15a9915aee3 superseded on integration before the gate started; this run
    produces NO VERDICT and claims nothing, because a claim on a superseded tree is not evidence about the tip

So a re-run is a repair only for a sha that is still the tip when it is re-run - which is the same condition
the first attempt needed. Once the branch has moved on, the measurement lives in that attempt's log and the
record cannot carry it: the workflow refuses by design, because a verdict about a superseded tree is not
evidence about the tip. The real cost of a late anchor is therefore not one sweep, it is the verdict.
If the measurement must be kept, keep it where the run kept it - the failing chunk logs and the run's own
closing block - and say in the withdrawal note that it was measured and unpublished, which is what
`gate-claims/WITHDRAWN.md` is for.

**A run that measured nothing has nothing to carry.** Run 52807331224 for `7d523aa` failed in its
"Is this run still relevant?" job (163489905808) and its gate job (163490028012) reads `skipped`, so there is
no log to replay and a re-run there would publish an empty verdict. Check which job failed before re-running
one: a relevance refusal is not a recorder refusal.
