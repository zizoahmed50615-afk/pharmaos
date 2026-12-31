# BASELINE, the tree this evidence is about

**Baseline commit: `c3a1108b0c87e976d5f4868598b18c3d285125bd`**
"BASE-02: the gates measure the question they print, and the lot-trace panel gets a way out",
committed 2026-12-31 02:49:53 +0200 (read from `git log` on a clone of the repository).

Every claim below is about that commit and no other. A later report that does not name this sha is
about a different tree.

## Why this sha and not the tip

The tip moved while this file was being written, by three commits.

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

So this matrix is anchored on `c3a1108b`. If you are reading it a week from now and the tip is
elsewhere, that is expected: re-run the commands in the last section against the new tip and write a
new file. Do not edit this one to point at a newer sha.

## The roadmap's own baseline table is stale

`docs/ERP-MASTER-ROADMAP-v3-ar.md` section V3-2 (lines 1573–1655 at `c3a1108b`) names
`425dc1e33a076ec9fe3bf13fbcfda8b03a430847` as the head of `main` and records `plan-execution` as
`identical` to `main`. Both statements are false at `c3a1108b`: `main` is `c3a1108b` (then
`016d58a`), and `plan-execution` is still `425dc1e`, one commit behind `main`. That table is left
unedited on purpose, it is the roadmap as delivered, and this file is where the current numbers
live.

## The six gate runs at `c3a1108b`

Read from `GET /repos/zizoahmed50615-afk/pharmaos/actions/runs?head_sha=c3a1108b…` at 03:09 and
again at 03:17 EET on 31 December 2026. `status`/`conclusion` are GitHub's own fields, not a
summary of them.

| workflow | run | status at 03:17 EET | conclusion |
| --- | --- | --- | --- |
| API gate (container) | [52873697330](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697330) | in_progress | none yet |
| CI | [52873697165](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697165) | in_progress | none yet |
| Queue check | [52873697329](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697329) | completed | success |
| Till gateway, the acceptance gate on a hosted Windows runner | [52873697433](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697433) | completed | success |
| Design and quality gates | [52873697336](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697336) | in_progress | none yet |
| Release record (the five register rows, recorded by the run) | [52873697267](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52873697267) | completed | success |

**Three of the six had no conclusion when this file was written.** No row here is green by
assumption: an in-progress run is written as `none yet`, and the plan's own rule
(`docs/ERP-MASTER-ROADMAP-v3-ar.md` V3-9, BASE-02's acceptance line) is that BASE-02 closes only on
a green re-run of the Design gate at the new sha. Run `52873697336` is that re-run and it is the row
to read first when it lands.

## What the record refs say about `c3a1108b`

A verdict is not committed to the branch it certifies (the reason is written in
`gate-verdicts/README.md`); it is pushed to a ref keyed by the sha. Read on 31 December 2026:

| ref | file | what it records | source |
| --- | --- | --- | --- |
| `api-gate-record` | `gate-claims/c3a1108b….claim.txt` | `run_id: 52873697330`, `written_at: 2026-12-31T00:50:26+00:00`, `ceiling_minutes: 90`, `expires_at: 2026-12-31T02:20:26+00:00` | the file itself, fetched from the ref |
| `api-gate-record` | `gate-verdicts/c3a1108b….txt` or `.green.txt` | **absent at 03:20 EET.** The sweep had not finished, so no certificate exists | `git ls-tree -r origin/api-gate-record \| grep c3a1108b` returns the claim file only |
| `release-record` | `gate-verdicts/release-c3a1108b….md` | the five design-register rows, each the exit code of its own command: `check:money` 0, `check:fixture-money` 0, `check:receipt-print` 0, `check:packaged-trust` 0, `check:licence-activation` 0, all PASS; written by run 52873697267 at `2026-12-31T00:51:28Z` | the file itself |
| `contrast-record` | `contrast-stability/c3a1108b….json` | `{"taken_at":"2026-12-31T01:03:57.834Z","sha":"c3a1108b","runs":5,"verdict":"green"}` | the file itself |

The same release-record file lists all six workflows and their state *as the API reported them while
it was written*: CI, Till gateway, Release record, API gate and Design all `in_progress`, Queue check
`success`. That is the same picture as the table above, from a second source.

## Skipped tests

15 tests skipped in the last completed API-gate sweep. The count and the names come from the gate's
own certificate, not from a list written by hand:

- certificate: `api-gate-record:gate-verdicts/425dc1e33a076ec9fe3bf13fbcfda8b03a430847.green.txt`
  (run `52857549019`, claimed 2026-12-30T23:51:41Z)
- its own lines: `api gate: COMPLETE - 234 of 234 chunks pass, 15 skipped` and
  `api gate: SKIPPED, NOT MEASURED: 15 test(s) in chunk(s) 2, 5, 72, 76, 206, 215`

`425dc1e3` is the parent of `c3a1108b`. The `c3a1108b` sweep is in flight, so its own skipped set is
not yet written; `docs/skipped-tests.md` carries the 15 names and says the same thing there.
The diff `425dc1e3..c3a1108b` is the BASE-02 fix and touches 16 files
(`git diff --name-only 425dc1e3 c3a1108b`: the gate and contrast scripts, `docs/dev/stores-rig.md`,
three `packages/ui` components, `tools/design-rules/surface-floors.json`, the roadmap, and
`apps/api/tests/test_record_gate_verdict.py`). **None of the seven files that carry the 15 skipped
tests is in that list.** That is an argument, not a measurement: the certificate for `c3a1108b` is
the measurement, and it does not exist yet.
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

1. **The API gate's own conclusion at `c3a1108b`.** In flight at 03:17 EET; the claim's ceiling is
   02:20:26Z (04:20 EET). Settle it with: `git fetch origin +refs/heads/api-gate-record:refs/heads/api-gate-record && git show api-gate-record:gate-verdicts/c3a1108b….green.txt` (a red verdict lands as `.txt` without `.green`).
2. **CI and Design and quality at `c3a1108b`.** In flight. Design is the row BASE-02 closes on.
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

## How to re-check this in a week

    git ls-remote https://github.com/zizoahmed50615-afk/pharmaos.git refs/heads/main
    curl -s "https://api.github.com/repos/zizoahmed50615-afk/pharmaos/actions/runs?head_sha=<sha>"
    git fetch origin +refs/heads/api-gate-record:refs/heads/api-gate-record +refs/heads/release-record:refs/heads/release-record +refs/heads/contrast-record:refs/heads/contrast-record
    git show api-gate-record:gate-verdicts/<sha>.green.txt
    git show release-record:gate-verdicts/release-<sha>.md

If `<sha>` is not `c3a1108b`, you are measuring a different tree and this file's numbers do not
carry over.
