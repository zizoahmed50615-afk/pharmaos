# BASELINE, the tree this evidence is about

**BASELINE DECLARED: `1dcde37d337124f0849d02141f9c58c838bb3e03`** - "Plant mechanism: three plants proved
on this tree (#16)", the merge of `da63d958` and `0c73d1fe`, merged 2026-12-31 at 10:27:45Z.

Everything a reader needs to check that declaration is in this section and nothing in it needs a log that
has expired.

### The six runs on that sha, each read from its own conclusion

| workflow | run | conclusion |
| --- | --- | --- |
| CI | [52948045138](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52948045138) | success |
| Queue check | [52948045121](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52948045121) | success |
| Release record | [52948045116](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52948045116) | success |
| Till gateway (windows-latest) | [52948045120](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52948045120) | success |
| Design and quality gates | [52948045136](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52948045136) | success |
| API gate (container) | [52948045159](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52948045159) | success |

### The API gate's own certificate for this sha

`api-gate-record:gate-verdicts/1dcde37d337124f0849d02141f9c58c838bb3e03.green.txt`, recorded by that run at
`2026-12-31T11:17:34Z`. Its own closing line:

    api gate: COMPLETE - 235 of 235 chunks pass, 15 skipped

This is the sha's **own** certificate, not a carried answer from an earlier commit: the file's first line is
`1dcde37d337124f0849d02141f9c58c838bb3e03` and nothing else.

### The register's verdict and its record

The design run's own sentence:

    verdict: 91 row(s) from 4 record(s) - 0 not PASS, 0 could not be measured, 0 declared not applicable, budget 3, 4 not measurable in ci

The durable row table is `register-record:register/1dcde37d337124f0849d02141f9c58c838bb3e03.json` at ref
commit `0f3c90db`: **91 rows, of which 87 PASS and 4 are NOT MEASURABLE HERE** (the four artefact gates
declared in `tools/design-rules/gate-environments.json`), sha256 of the sorted green row names
`fb0a86d65a7425ef5d1847fc9ade95af9f46ba473c1a245e1125ae62b147db92`.

### The tests that did not run

The gate skipped **15 tests** and still reported `COMPLETE`, because a chunk counts green when it completes
and a skipped test does not stop it. All fifteen are named in `docs/skipped-tests.md`, measured on this sha,
with the gate's own reason for each.

One of them is not a detail: **`tests/catalog/test_integration_pipeline.py:130`
`test_publish_gate_blocks_pending_permission` is the only database-level control behind DATA-01** - it
exercises `ref.assert_publishable` refusing to publish a catalogue whose source still says
`permission_pending`. That control is never exercised by a green gate, and a green gate says nothing about it.

### Two things a reader should be told rather than left to discover

**This sha is an ancestor of the tip by now, and that is what a baseline is.** The commits after it carry
forward on top of it; they do not replace it as the tree the launch was measured on. A claim that names no
sha is a claim about no tree.

**The register workflow can change without being measured before merge.** `design-gates.yml` has no
`pull_request` trigger. Its triggers are pushes to `main`, `integration`, `feat/enterprise-transformation`
and `plan-execution`, `workflow_dispatch`, and a nightly schedule at 00:45 UTC - so a change to the register
is first measured by the run after it lands. This is a real limit of this baseline's evidence, not a detail
of the tooling.

**And one concession, stated because it is the sort of thing this file exists to catch.** The step that
prevents a disagreeing publisher from writing a durable record (`steps.readers-agree.outcome` in the
register's verdict job) is proved by the workflow's own condition, not by a forced failure: no run has yet
been made with that guard deliberately failing. A forced-failure rehearsal is owed.

**Executed on 31 December 2026, run `52972638246` on `2b17d7b`.** The guard ran in CI for the first time,
against a real merged record, and its own line was:

```
OK  the two readers agree, and the rule holds in both directions
```

Its two neighbours in that job said `merged record written to /tmp/pharmaos-register/progress-2b17d7b.json:
91 row(s) in declared order` and `every row in the union is a pass, or a declared not applicable`, and the
run's own sentence was `the register measured 2b17d7b1bef198f53d12408b783cfb381130461e and reported 174
green, 0 failed, 2 not measured, 6 not applicable, over 182 step(s) from 5 quarter record(s).` So the guard
is no longer "proved by wiring, execution owed": it is executed, on a record this tree wrote. What stays
owed is the other half - a run with the guard **deliberately failing**, which is what proves the publish
step actually refuses rather than merely being conditioned.

**The digest did not move, and that is the strongest thing in this record.** The record published for
`2b17d7b` carries digest `fb0a86d6`, character for character the same as `1dcde37d`'s. The green set is
identical between the declared baseline and this tip: four merges later, nothing that was green became red
and nothing that was red became green. The union proof explains the count in its own words too - `92
declared, 1 excluded as aggregates (check:register), 91 required` - so the 92 against 91 is the register not
measuring itself, not a row that went missing.

### The register's population, and why it did not change on 31 December

The register declares **92 steps** on the baseline sha, and the declaration above quotes **91 rows** of
them (the aggregate itself is the ninety-second and is not a row). On 31 December a new guard,
`check:register-readers-agree`, was added to the tree - it proves the aggregate and the publisher classify
every row the same way - and it is **declared outside the register's population rather than as a row of
it**, for the same structural reason `check:populations` is: it reads the merged record the register writes
moments earlier, so a row of `check:all` would run beside the register with nothing to read and pass over
an empty comparison. It runs in the register's verdict job immediately before the publish step, and the
publish step is conditional on its outcome.

So the count a later reader sees is 92 before and after, and the 91 rows and the digest above stay exactly
what they were measured as on `1dcde37d`. If a future change does add a row, the count moves and this
section gains a line with its date - a count that moves without a note beside it is how a reader meets a
discrepancy and cannot tell it from a defect.

### What was measured before this declaration

Everything below this section was measured on `c3a1108b0c87e976d5f4868598b18c3d285125bd`, an earlier tree, and
is kept as the record of those measurements. It is not the baseline. Where a number below disagrees with the
numbers above, the numbers above are the declared baseline's.

## The tests the gate skipped

Named once, in the declaration at the top of this file, and listed with the gate's own reason for each in
`docs/skipped-tests.md`, measured on the baseline sha. This heading used to carry a second copy of the same
claim in a different voice; two voices for one fact is how a document starts disagreeing with itself.

## Why `c3a1108b` was measured and not the tip that existed on 31 December

When the `c3a1108b` measurements below were taken, the tip moved while the file was being written, by
three commits. That sentence is about that era; the declared baseline above is `1dcde37d`.

- At 03:06 EET `git ls-remote origin refs/heads/main` returned `c3a1108b…`, the same sha the
  task that asked for this file named.
- At 03:09 EET the GitHub API (`/repos/zizoahmed50615-afk/pharmaos/branches/main`) returned
  `016d58a1a4e99141d40397b0e9ff5d04bda41baa`, `protected: true`, committer date
  `2026-12-31T01:09:00Z`. The three commits above `c3a1108b` are `f2a484a` ("PROOF: the merge path
  exists", an empty commit deleted after the test), `6379c2f` ("PROOF: the merge path exists") and
  `016d58a` ("PROOF: a direct push to main must be refused"), branch-protection probes, not product
  changes.
- The API for `016d58a` returns four runs (Queue check `52876246196` success, Release record
  `52876246150` success, CI `52876246156` in progress, Design and quality `52876246245` in progress)
  and **no API gate run**. `c3a1108b` is the newest commit with a full six-workflow set.

One more move, after this file was written: at 04:35 EET on 31 December `main` was `dec1705`, a merge
of pull request #12 (the README correction, the removal of the two workbook-derived review files, and
the five governance documents). That tree has its own runs and none of them is in this matrix.

So **this matrix** - the `c3a1108b` measurements below - is anchored on `c3a1108b`. If you are reading it
a week from now and the tip is elsewhere, that is expected: re-run the commands in the last section
against the new tip and **write a new section**, not a new file and not an edit to this one. Do not edit
this matrix to point at a newer sha - and do not read that instruction as being about the declaration at
the top of this file, which is the baseline and will be superseded by a later declaration in a later
section, never by rewriting history here.

## The roadmap's own baseline table is stale

`docs/ERP-MASTER-ROADMAP-v3-ar.md` section V3-2 (lines 1573–1655 at `c3a1108b`) names
`425dc1e33a076ec9fe3bf13fbcfda8b03a430847` as the head of `main` and records `plan-execution` as
`identical` to `main`. Both statements are false at `c3a1108b`: `main` is `c3a1108b` (then
`016d58a`), and `plan-execution` is still `425dc1e`, one commit behind `main`. That table is left
unedited on purpose, it is the roadmap as delivered, and this file is where the current numbers
live.

## The six gate runs at `c3a1108b`

Read from `GET /repos/zizoahmed50615-afk/pharmaos/actions/runs?head_sha=c3a1108b…` at 03:09 and
again at 03:17 EET, then finally at 04:35 EET on 31 December 2026, when all six had completed.
`status`/`conclusion` are GitHub's own fields, not a summary of them.

| workflow | run | conclusion | what it measured |
| --- | --- | --- | --- |
| API gate (container) | [52873697330](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697330) | **success** (01:36:20Z) | `api gate: COMPLETE - 234 of 234 chunks pass, 15 skipped` |
| Queue check | [52873697329](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697329) | **success** (01:51:08Z) | its own row |
| Till gateway, the acceptance gate on a hosted Windows runner | [52873697433](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697433) | **success** (01:04:53Z) | its own row |
| Release record (the five register rows, recorded by the run) | [52873697267](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697267) | **success** (01:51:34Z) | five design-register rows, each exit 0 |
| CI | [52873697165](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697165) | **failure** (01:36:40Z) | job `JS, format / lint / typecheck / build / i18n / tests`, step 17 `Run pnpm test (UTC, the pharmacy's clock, and one ahead of it)` |
| Design and quality gates | [52873697336](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697336) | **failure** (01:40:11Z) | job `The register, quarter c` step 14 `check:register, quarter c, with its progress file` **and** job `The register, quarter d` step 14, same step name with `quarter d` |

**The tree at `c3a1108b` is not green by the six conditions: two of the six are red.** The step and
job names above come from `GET /repos/…/actions/runs/<id>/jobs`, which is public; the failing
commands' own output does not, because run logs need a token (see below).

What that means for BASE-02, stated precisely:

- **BASE-02's own row passed.** Quarter b, the row BASE-02 was opened for, is `success` at
  `c3a1108b`; the same row was the `failure` at `425dc1e3` that opened the issue.
- **The gate is still red, in the two quarters that were passing before.** Quarters c and d now fail
  at `check:register`, and CI fails in `pnpm test` in the JS job. Whether that is the BASE-02 fix
  exposing something, or something else landing in the same tree, **is not established here**: the
  logs are not readable from outside, and this file does not guess.
- The register's aggregate job (`The register's aggregates, do the four quarters union to the
  declared list`) is `success`, which is exactly the kind of green that must not be read as the gate
  being green. It aggregates four quarters, two of which failed.

**A row is not a gate.** BASE-02's own row is green while BASE-02 does not close: its acceptance line is
a green Design run at the new sha, and the run is red. The row and the gate must not be reported as the
same thing anywhere in this document or downstream of it.

## Finding: a green aggregate over two red quarters

The job named `The register's aggregates, do the four quarters union to the declared list` concluded
**success** on `c3a1108b` while quarters c and d concluded **failure**. Read from the code at `main`:
each quarter uploads its progress record with `if: always()`, so a failed quarter still hands over a
record; `check-register.mjs --prove-union` refuses a row in two slices, a declared row in none and a row
that is not declared, and writes the merged record; nothing in the chain exits non-zero because a row in
that record says FAIL. The job answers its own name truthfully (the union of the lists is clean) and
answers a narrower question than a reader takes a green there to mean.

This is the shape worth hunting in every job whose name is a verdict: a green that unions reds. The
requirement that closes it, and the plant that proves the requirement bites, are written in
`docs/register-aggregate-rule.md`.

**Reproduced on `9556d1e`, the tree the fix is landing on.** Design run
[52904158311](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52904158311), the merge of
pull request #13, read from `GET /repos/…/actions/runs/52904158311/jobs` on 31 December 2026. Every
time below is that job's own `completed_at`, all in UTC:

| job | conclusion | completed_at (UTC) |
| --- | --- | --- |
| The register, quarter a | success | 05:12:31 |
| The register, quarter d | success | 05:12:46 |
| The register, quarter b | **failure** | 05:11:15 |
| The register, quarter c | success | 05:34:04 |
| The register's aggregates, do the four quarters union to the declared list | **success** | 05:34:36 |

The aggregate concluded success 32 seconds after quarter c, and 23 minutes after quarter b had failed.
This is not a historical anecdote from two hours earlier: it is on a sha that carries a direct API-gate
certificate, produced by the code that is on `main` now.

Which colour is the lie, stated once so it is not read as either a blanket red or a blanket green: **the
workflow's overall colour is correct**, because quarter b's job is red and the run is red. **The aggregate
job's colour is the one that misleads**, because its name reads as the register's verdict and it answered
green over a quarter it was aggregating. The step that closes it, in the aggregate arm's own words: **a
quarter job that did not pass is a red here, record or no record.**

Quarter b's red on this sha is not a product defect and not a regression. The row is `check:weights`,
which threw `Error: no chrome target` at `apps/web/harness/check-font-weights.mjs:77` and exited 1. On
the same sha, CI's JS job measured "14 icon+label pairs measured, 0 clipped" on Chromium 159.0.8154.58,
while the Design runner had .112 and refused. That is example 5 in the last section.


## What the record refs say about `c3a1108b`

A verdict is not committed to the branch it certifies (the reason is written in
`gate-verdicts/README.md`); it is pushed to a ref keyed by the sha. Read on 31 December 2026:

| ref | file | what it records | source |
| --- | --- | --- | --- |
| `api-gate-record` | `gate-claims/c3a1108b….claim.txt` | `run_id: 52873697330`, `written_at: 2026-12-31T00:50:26+00:00`, `ceiling_minutes: 90`, `expires_at: 2026-12-31T02:20:26+00:00` | the file itself, fetched from the ref |
| `api-gate-record` | `gate-verdicts/c3a1108b….green.txt` | a full green sweep: `api gate: COMPLETE - 234 of 234 chunks pass, 15 skipped`, recorded by the run at `2026-12-31T01:36:11Z`; the same directory also holds `c3a1108b….txt`, the completed-verdict record that says `verdict: green`, `red: none`, `skipped: 15` | the files themselves |
| `release-record` | `gate-verdicts/release-c3a1108b….md` | the five design-register rows, each the exit code of its own command: `check:money` 0, `check:fixture-money` 0, `check:receipt-print` 0, `check:packaged-trust` 0, `check:licence-activation` 0, all PASS; written by run 52873697267 at `2026-12-31T00:51:28Z` | the file itself |
| `contrast-record` | `contrast-stability/c3a1108b….json` | `{"taken_at":"2026-12-31T01:03:57.834Z","sha":"c3a1108b","runs":5,"verdict":"green"}` | the file itself |

The same release-record file lists all six workflows and their state *as the API reported them while
it was written*: CI, Till gateway, Release record, API gate and Design all `in_progress`, Queue check
`success`. That is the same picture as the table above, from a second source.

## Skipped tests

15 tests skipped in the last completed API-gate sweep. The count and the names come from the gate's
own certificate, not from a list written by hand:

- certificate: `api-gate-record:gate-verdicts/c3a1108b0c87e976d5f4868598b18c3d285125bd.green.txt`
  (run `52873697330`, recorded 2026-12-31T01:36:11Z)
- its own lines: `api gate: COMPLETE - 234 of 234 chunks pass, 15 skipped` and
  `api gate: SKIPPED, NOT MEASURED: 15 test(s) in chunk(s) 2, 5, 72, 76, 206, 215`

This is measured at the baseline sha itself. The set is identical to the one the previous sweep
(`425dc1e3`, run `52857549019`) named: same 15 tests, same six chunks, same reasons, so nothing in the
BASE-02 fix changed which tests the gate skips. `docs/skipped-tests.md` carries the 15 names.
## The tool and runtime versions these runs used

These are read from the files that select the versions, because the runs' own logs cannot be read
from outside the repository (see the next section). Nothing here is read from a log.

| what | version | where it is pinned |
| --- | --- | --- |
| Node | 22 | `.nvmrc` (content: `22`); `package.json` `engines.node`: `>=22 <25` |
| pnpm | 10.34.3 | `package.json` `packageManager`: `pnpm@10.34.3` |
| Python (API) | `>=3.12` | `apps/api/pyproject.toml` line 9; package version `1.1.0` |
| PostgreSQL / gate image | built by `Dockerfile.gate`, whose last layer runs `pharmaos_api.services.gate_environment` inside the image so it cannot be built unless it can do what the gate tests | `Dockerfile.gate` |
| CI, Queue check, Design and quality, Release record, API gate, contrast | `ubuntu-latest` | `.github/workflows/{ci,queue-check,design-gates,release-record,gate-image,contrast-stability}.yml` `runs-on:` lines |
| Till gateway | `windows-latest` (written out, not a variable) | `.github/workflows/till-gateway-windows.yml:92` |

The release record's log tails quote paths under `/home/runner/work/pharmaos/pharmaos`, which is
GitHub's hosted Linux runner. That is the one place a log line does appear in a readable record.

## What could not be measured, and why

1. **Why CI and the Design gate failed at `c3a1108b`.** The jobs and steps are named above from the
   jobs API; their output is not readable without a token, so the first failing assertion is unknown
   here. Settle it by reading the run logs from a lane that holds the token, or by re-running the two
   jobs on a tree that is otherwise unchanged.
2. **Whether the c and d failures are caused by the BASE-02 fix.** Quarters c and d passed at
   `425dc1e3` and fail at `c3a1108b`; that is a correlation with a one-commit difference, not a cause.
3. **Run logs.** `GET /repos/…/actions/runs/52873697330/logs` without a token returns
   `403 {"message": "Must have admin rights to Repository."}`. So no step log, no printed tool
   version, no failure line can be read by anyone outside the repository's admin.
4. **Artifact contents.** `GET /repos/…/actions/artifacts/{id}/zip` without a token returns
   `401 {"message":"Requires authentication"}`. The artifact *list* is public: `total_count: 458`.
   I read the first page of 100 names, and in that page the families are
   `api-gate-failures-<sha>` 13, `register-a` 8, `register-b` 8, `register-c` 8, `register-d` 8,
   `release-record-<sha>` 22, `rendered-frames-<sha>` 33. The other 358 names were not read, and
   not one byte of any artifact was opened while writing this file.
5. **Packages.** `GET /users/zizoahmed50615-afk/packages?package_type=container` without a token
   returns `401`. Whether a container package is published is therefore **not proven** from
   outside; a repository-scoped check returning 404 would not settle it either.
6. **Nothing here is a machine.** No run in this set is a clean Windows machine, a printer, a cash
   drawer or a real pharmacy file. V3-3's RISK-03 stays open regardless of how green these six runs
   get.

## What a green job does not mean

Six instruments in this tree answered a narrower question than their names ask. None of them is
broken; each is a green that a reader will take for something it did not measure. They are listed here
because the next person will otherwise trust a green line again.

### 1. `check-suite-population`: files against the manifest, not tests against a run

`apps/api/scripts/check-suite-population.py` compares `tests/suite-manifest.json` with every
`test_*.py` under `tests/`, walked recursively, and says so in its own docstring: "It asserts the
population and NOTHING ELSE. It does not run pytest, it does not need a database, and it does not check
a count, a threshold or a badge". A green there means **the file sets match**. It says nothing about the
tests inside those files: at `c3a1108b` the API gate skipped 15 tests in six chunks and still reported
`234 of 234 chunks pass` (see above). A suite whose files are all listed can have a quarter of its
assertions never run, and this gate will be green while it happens. It answers a question about files;
the question a reader hears is about coverage.

### 2. The relevance guard: a ref that cannot exist on a pull request

Both gates guard their expensive jobs with `gh api repos/<repo>/git/ref/heads/${GITHUB_REF_NAME}` under
`set -eu`. On a pull request `GITHUB_REF_NAME` is `<n>/merge`, no such branch ref exists, the guard exits
non-zero, and every job that `needs:` it is **skipped rather than failed**. Two workflows, two different
states of the same defect:

- **Observed, in `gate-image.yml`** (`pull_request:` at line 91). Two windows, two denominators,
  because a count without its window is a claim:
  - **This file's window:** the most recent 200 runs (two pages of `GET /repos/…/actions/runs`,
    read 04:40 EET on 31 December 2026). Of the 19 `gate-image` runs on `pull_request`, **16 concluded
    `failure`, 3 had no conclusion because they were still in flight when the page was read, and none
    concluded success**. Across all workflows in the same
    200 runs, 124 are `pull_request` runs and 68 of those succeeded, so passing on a pull request is
    possible in this repository and the never-green property belongs to the workflow that carries the
    guard, not to pull requests.
  - **The verifier's whole-history window:** 11 `pull_request` failures across 190 runs, alongside 17
    `push` successes, 4 `workflow_dispatch` successes and 63 `push` failures. I could not reproduce
    those numbers from the API at 04:40 (my 200-run window gives 47 `pull_request` failures and 42
    `push` successes), so the two windows are not the same window and neither is written here as the
    other's correction.
  - **Opened, not inferred from a colour:** the two fastest failures,
    [52881391152](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52881391152) (9 s) and
    [52881829291](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52881829291) (10 s), both
    failed in the job `Is this run still relevant?` at the step `Compare this sha with the branch tip`,
    and both left the real job (`Build the gate image, prove it can, then run the gate inside it`)
    **skipped**. A pull request therefore gets a red check that says nothing about the code, and no
    gate verdict at all.

- **Latent, in `design-gates.yml`**: its `on:` is `push` to four branches, `workflow_dispatch` and a
  nightly `schedule`, with no `pull_request` trigger, so the same guard cannot fire there today. It would
  bite the day a PR trigger is added.
- **Observed, the other half of the same shape**, in `design-gates.yml`'s own comment for 28 December
  2026 (run `52365911746`): every work step in the quarters was skipped as superseded and **the job still
  concluded success, because a job whose steps were skipped has not failed**.

The mechanism is shared and general: **a job that measured nothing reports a colour that a reader takes
as a verdict about the tree**, green when its steps were skipped, red when its guard could not read a ref
that never existed. Neither colour is about the code.

### 3. The register aggregate: a union of lists, not of verdicts

Covered in the finding above, and reproduced on `9556d1e` there with each job's own `completed_at`. A
reader who opens the run and sees four green jobs at the top is reading a union of row names; the
quarter underneath was red.

**The names expire, the count does not.** A green quarter is checkable by name only while its artifact
lives. The progress record is uploaded as `register-<quarter>.json` with `retention-days: 3`, and the
summary sentence names rows only when they failed, were not measured, were not measurable or were
population-silent. Three days after a green quarter the only surviving record is a count, and "was row
X measured on that sha" has no answer from the repository. That is why #17 prints the sorted row names
and a sha256 of them into the step summary and the log, where they outlive the artifact.

### 4. A register where every row abstains reads as green

Reproduced by the verifier on 31 December 2026, before the fix: it set all 91 rows of a synthetic record
to exit 69 with a first line beginning "NOT APPLICABLE". The union proof exited 0. The verdict exited 0,
printing "every row in the union is a pass, or a declared not applicable" and "0 not PASS, 91 declared
not applicable". A run in which nothing was measured was exactly as green as a run in which everything
passed, and the only difference was a count in a log. The predicate was `startsWith('NOT APPLICABLE')`,
so "NOT APPLICABLE: I gave up" abstained too.

Two things close it, both now in the script: an abstention is declared only when the row's own first line
begins NOT APPLICABLE, and a 69 that says nothing is red like any other non-verdict; and abstentions are
bounded by a declared budget of 3, printed on the verdict line of every run, over which the verdict is
NOT MEASURED (exit 78) rather than a pass. `docs/register-aggregate-rule.md` records both as amendments
with their reasons.

### 5. A missing browser, reported as a font-weight failure

Design run 52904158311 on `9556d1e`, quarter b: the row `check:weights` threw `Error: no chrome target`
at `apps/web/harness/check-font-weights.mjs:77` and exited 1, so the register recorded a red row about
font weights. `check:labels`, in the same situation on the same runner, exits 78 and is recorded NOT
MEASURED. Two instruments were asked the same question and gave two different kinds of answer, and the
refusing one was the better instrument: "I could not attach to a browser" is not a fact about font
weights.

It was not the tree. On the same sha, CI's JS job measured "14 icon+label pairs measured, 0 clipped" on
Chromium 159.0.8154.58, while the Design runner had .112 and refused. Three harness gates carried the
same throw (`check-font-weights.mjs:77`, `check-bidi.mjs:118`, `check-cash-movements.mjs:65`); all three
now exit 78 with a named NOT RUN sentence instead. A red that names a product property, caused by an
instrument that could not reach its browser, is the same defect as a green that measured nothing: the
colour is about the instrument, not about the tree.

### 6. Coverage that looks complete: `tools/tests` sits outside every ruff target

Found by the preflight lane on 31 December 2026, and kept here because it is the same shape without a
colour. The lint gate runs `python -m ruff check src tests ../../tools/catalog-egypt` from `apps/api`,
and the ratchet runs the same three targets (`tools/lint-rules/check_ruff.py:45`, `TARGETS = ["src",
"tests", "../../tools/catalog-egypt"]`). `tools/tests` is in none of them. A file there with an unused
import was invisible to the ratchet, not because it passed but because nothing asked it. The import is
fixed; the gap is written here rather than closed with a `noqa`, because a `noqa` in an unmeasured file
says the file was considered when it was not.

### The rule this section exists to leave behind

Before a green job is used as a verdict, read what it compares. Three questions, in order: what are its
two inputs, which one of them is the tree, and what does it print when the other one is missing? A job
that cannot answer the third with a number or a named refusal is a job whose green is a claim.

## How to re-check this in a week

    git ls-remote https://github.com/zizoahmed50615-afk/pharmaos.git refs/heads/main
    curl -s "https://api.github.com/repos/zizoahmed50615-afk/pharmaos/actions/runs?head_sha=<sha>"
    git fetch origin +refs/heads/api-gate-record:refs/heads/api-gate-record +refs/heads/release-record:refs/heads/release-record +refs/heads/contrast-record:refs/heads/contrast-record
    git show api-gate-record:gate-verdicts/<sha>.green.txt
    git show release-record:gate-verdicts/release-<sha>.md

If `<sha>` is not `c3a1108b`, you are measuring a different tree and this file's numbers do not
carry over.

## Reconciliation, 31 December 2026 06:40 EET

Two things moved after the body of this file was written, and neither changes its numbers - it changes
which sha they should be pinned to next.

**`main` is now `6fb63fc`**, the merge of pull request #15 (`dec1705` + `623c260`). It is the first sha
in this repository's recent history that can satisfy all six conditions on its own commit, because the
merge touched `.github/workflows/gate-image.yml` and `apps/api/scripts/check-suite-population.py`, both
inside the gate's path filter. The earlier limitation stands as a rule rather than an excuse: a
docs-only sha can never produce a gate-image or Till run, so the baseline sha has to be one that
touches a measured path.

**What is true of `6fb63fc` right now, at 06:40 EET:** CI, Queue check and Release record are green on
it (runs 52898934862, 52898934932, 52898935095). Its Design, Till and gate-image runs are still going -
they were re-dispatched at 04:21Z after an earlier attempt was cancelled on a mistaken reading of the
clock, and a sweep takes 38 minutes. **No certificate names `6fb63fc` yet**, and the record ref has not
moved since 04:11Z. Until one does, the reader answers CARRIED at `623c260` for this sha, which is true
and is not a sweep of `6fb63fc`.

So this file's matrix still describes `c3a1108b`, and the sha to pin next is `6fb63fc` **if and only
if** its own six runs land green. Nothing in the numbers above is withdrawn by that.

**What happened next, added at 08:51 EET (06:51Z) the same morning.** `6fb63fc`'s six runs did land
green, and then the queue moved twice more: `9556d1e` (the merge of #13) and `38be623` (the merge of
#14). By 06:34Z on 31 December `38be623` carried a direct certificate naming itself
(`api-gate-record:gate-verdicts/38be62356d21e3578716682bb270aaf427a17b9b.green.txt`, whose own line is
"api gate: COMPLETE - 234 of 234 chunks pass, 15 skipped") and a green Design run in which all four
quarters passed (52910687802, success 06:28:38Z). That is the first tip this repository has had that
satisfies all six conditions on its own commit.

This section is a snapshot of 06:40 EET and is left as written, because a snapshot that is silently
updated is a snapshot a reader cannot date. The rule from the top of the file still governs which sha to
pin: the last merge in the queue, provided it touches a measured path, and never a docs-only commit,
which cannot produce a gate-image or Till run at all.

## BASE-02's closing sentence, quoted by digest

BASE-02 closed on `c3a1108b` with quarter b's job reporting, in its own line at 01:10:07Z (job
163691349758, step `check:register, quarter b, with its progress file`):

    REGISTER (quarter b of 4 - row(s) 24-46 of 92 declared)  92 declared, 22 ran, 22 green, 0 failed, 0 not measured, 0 not measurable in ci, 0 not applicable, 1 excluded as aggregates; population sentences 2 of 22 declared row(s) in this chain emitted

That count is not a name. A count of 22 is satisfiable by 22 different rows on two different days, and
the record that carried the names was uploaded with `retention-days: 3`. So when BASE-02's evidence is
quoted anywhere in these documents, quote the digest:

    sha256 of the sorted green row names = c9c6f3078bc039ed95c00870b2d05884938e687a4a20de76ffa507940119ab14

Computed from the declaration at `c3a1108b`, not from the run: `apps/web/package.json`'s `check:all`
parses to 92 steps, `ceil(92/4) = 23`, so quarter b is rows 24 to 46, which the job's own header states;
the 23 rows less `check:register` (the job's "1 excluded as aggregates") are the 22 green rows, sorted,
joined with newlines, hashed. The print that produces this digest inside a run landed in #17, after that
run, so this is the digest those 22 names hash to rather than a digest a log printed. A later quarter b
that measured the same 22 rows prints the same digest; one that measured a different 22 prints a
different one, which is the whole reason to quote it.

## The LATENT and OBSERVED labels, reconciled

The relevance guard in the last section carries two different labels for one mechanism, and a reader has
to know which is which before quoting either. Re-read on 31 December 2026 at `38be623`, the `main` of
the time:

- **OBSERVED in `gate-image.yml`**, and still reachable: the file carries `pull_request:` at line 91 with
a paths filter, so the guard fires on every pull request that touches a measured path. The observed
window stands as written: of 19 `gate-image` pull-request runs in my 200-run window, 16 concluded
failure, 3 were in flight and none concluded success, and two named runs
([52881391152](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52881391152),
[52881829291](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52881829291)) failed in `Is
this run still relevant?` at `Compare this sha with the branch tip`, leaving the real job skipped.
- **LATENT in `design-gates.yml`**, and still latent: its `on:` is `push` to four branches (line 19),
`workflow_dispatch` (line 23) and a nightly `schedule` at 02:45 Africa/Cairo (lines 29-30), with no
`pull_request:` trigger. LATENT is a statement about triggers, not about behaviour. The guard would
bite the day a pull request trigger is added, and nothing here claims it has bitten.
- **The two windows in that section are different windows** and neither is written as the other's
correction: my 200-run window and the verifier's whole-history window are different populations with
different denominators. Where they disagree, the disagreement is the finding, not a tie to break.
- **What is OBSERVED about the register aggregate is a separate fact from either**: two shas,
`c3a1108b` and `9556d1e`, each read from the runs' own job conclusions. It is not a window and it needs
no denominator. It is the same shape twice, which is what makes it a defect rather than an incident.

## The label environment is pinned to a named browser, 31 December 2026

`check:labels` refuses a verdict when the browser it measures in is not the browser the widths were
measured in, and it was right to. On 31 December it refused on a tree that had changed nothing about
labels:

- **run 52932407680**, JS job on `09c835c`, 08:41:23Z - `"chromium":"Google Chrome 159.0.8154.112"`,
  refused: `environment differs in chromium: recorded "Google Chrome 159.0.8154.58", now "Google Chrome
  159.0.8154.112"`.

**The fleet was mixed, not rolled.** Six JS jobs ran that night and five reported `.58`:

| sha | job | chromium |
| --- | --- | --- |
| `494e5ee` | 163811429961 | 159.0.8154.58 |
| `2ac31e1` | 163834028203 | 159.0.8154.58 |
| `a370df1` | 163856803095 | 159.0.8154.58 |
| `8600495c` | 163860016713 | 159.0.8154.58 |
| `1bfe438` | run 52928062920 | 159.0.8154.58 |
| `09c835c` | run 52932407680 | **159.0.8154.112** |

So `.112` was one runner, and a re-baseline to it would have been wrong: PR #23 copied `.112` into the
record and its own CI run reported `.58` and refused in the opposite direction (`environment differs in
chromium: recorded "Google Chrome 159.0.8154.112", now "Google Chrome 159.0.8154.58"`). #23 was closed
unmerged with that evidence, and the record stayed at `.58` until the pin below.

**The defect this exposed is the record's subject, not a nuisance.** A required check whose verdict
depends on which machine picks up the job is not a check, and a baseline declared on a lucky draw cannot
be re-verified tomorrow. So the browser is now installed at a named version instead of resolved from the
runner image: `tools/ci/pin-chromium.sh` fetches Chrome for Testing **159.0.8154.112**, verifies the
binary's own `--version`, exports it as `CHROME`, and stops the job with one sentence if the version it
got is not the version it asked for. `ci.yml` and `design-gates.yml` both call it, and
`check-tile-labels.mjs` reads `CHROME` instead of the hardcoded image path.

**The record now names the pinned build**, `Google Chrome for Testing 159.0.8154.112`. How it was
obtained, stated so the method matches the claim: from the pinned artifact's own `--version` output, run
on the downloaded binary - `browser pinned: Google Chrome for Testing 159.0.8154.112` - and not copied
from a run that refused.

**No width moved between the two versions that were both live tonight.** Both printed the same font
advance widths, to the hundredth of a pixel, and the same bundled font hash (`9f833bdc7002f8a0`):

    .58    advance widths {"Noto Naskh Arabic":85.94,"Segoe UI":91.35,"Tahoma":91.35,"Arial":95.38,"sans-serif":95.38}
    .112   advance widths {"Noto Naskh Arabic":85.94,"Segoe UI":91.35,"Tahoma":91.35,"Arial":95.38,"sans-serif":95.38}

The widths on the pinned build itself are printed by the run that carries this change; if any of them
moved against those two lines, that is a finding about the labels and the gate says so rather than
absorbing it.

**What this does not establish.** The check records font advance widths, not the rendered width of each of
the 34 labels. "The widths are stable" is therefore a statement about the font metrics the gate prints,
not about the labels; recording per-label widths is a change to what the instrument measures and is its
own row.

**What is pinned, and what is not.** The browser is pinned - `tools/ci/pin-chromium.sh` installs one named
version and stops the job in one sentence if the binary it got is not the binary it asked for - and every
job that renders and measures calls it: `ci.yml`, both rendered jobs in `design-gates.yml`,
`contrast-stability.yml`, `release-record.yml` and `target-size-baseline.yml`. **The font files are not pinned, and the record cannot tell a
same-named different font from the one it measured.** `installedFamily` is a list of resolved family
*names* compared by exact equality, and `bundledFonts` hashes only the app's own bytes - so a Noto Naskh
Arabic update, or a metric-compatible substitute answering to the name Arial, passes the comparison and
measures different widths, silently, with a green row. The browser mismatch at least refused and printed
both versions; this one does not refuse at all. A runner that lacks a family outright does refuse (it
names the missing family and exits 2), but that is the easy case and not the bound.

The row that closes it, not done here: resolve each declared family to its file and hash it -
`fc-match -f '%{file}'` plus a `sha256` per family - recorded beside the names the way `bundledFonts`
already records a hash, so a changed font file refuses like a changed browser does. It is not in this
change because it alters the recorded environment, and a baseline must not move its own baseline.

**A tree without the record is not a baseline.** The check used to write the environment it found whenever
the record was missing, which made a tree that lost the file accept any browser and bless it as the truth.
Absence is now a refusal with its own sentence - there is nothing to compare against, so there is no
measurement - and `--record-env` is the one deliberate way to write a baseline.
