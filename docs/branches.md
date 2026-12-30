# The branches, what each one holds, and who writes it

> **Two lines before you land a web-only commit.** A push touching only `apps/web` starts **no**
> container sweep: `gate-image.yml` is the only workflow with a path filter and `apps/web` is not in
> it. What measures it instead is `ci.yml` and `design-gates.yml`, both filterless. If the commit
> needs a container measurement, dispatch it -
> `curl -X POST -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" https://api.github.com/repos/zizoahmed50615-afk/pharmaos/actions/workflows/gate-image.yml/dispatches -d '{"ref":"main","inputs":{"workers":"1"}}'`
>
> - and say so in the landing note. A dispatch of a sha that is not the tip ends itself in seconds.
>
> **A dispatch buys a measurement only if the branch is QUIESCED until the run claims.** The queue is
> ten to fifteen minutes and a commit cadence of minutes beats it. Measured 30 December 2026: run
> 52780685087 was the dispatch of 34e55ea on main, created 15:27:10; its "Is this run still relevant?"
> job did not start until 15:41:35 - fourteen minutes of queue - and by then main was d28e7dab at
> 15:30:22. The relevance step failed, the gate job was skipped, and the run completed failure with NO
> VERDICT for 34e55ea. It was the tip when it was dispatched and stopped being the tip while waiting.
> So the rule is **dispatch AND freeze**, not dispatch: no commit lands on the branch from the dispatch
> until the run's claim names the sha.
>
> **And a second line, learned the hard way at 16:29 on 30 December 2026.** Artifact and documentation
> commits go in BEFORE a dispatch, never during one. A docs-only commit (3dc6712, the frames commit)
> landed while the design register was running for 17c35d9 and superseded it before a single quarter
> started: the run reads `failure` and its verdict job printed "THIS RUN MEASURED NOTHING: superseded by
> 3dc67128... before the quarters ran". The frames were worth landing; the timing cost the tip its
> design verdict, and the verdict had to be re-run.

Part 1, tasks ١.١ and ١.٣ of `docs/erp-plan-v5.md`: every branch's state in one table, the unique
branches archived rather than deleted, and their names collected here. Nothing in this file is a
branch decision to put to the owner.

Measured 30 December 2026, 01:28 (Cairo) with `git fetch origin '+refs/heads/*:refs/remotes/origin/*'`
and `git rev-list --count` in both directions. **Nine heads**, not four: the lane branches below were
created after the first version of this file, which is exactly why it now carries a timestamp and a
measurement rather than a count in prose.

| branch                       | head      | kind                                                                        | ahead of `plan-execution` | behind it | last commit                                                                    |
| ---------------------------- | --------- | --------------------------------------------------------------------------- | ------------------------- | --------- | ------------------------------------------------------------------------------ |
| `main`                       | `2cc4cc8` | integration target: receives `plan-execution` by fast-forward only          | 0                         | 48        | 2026-12-29, "fix(gates): a browser that will not attach is not a failing page" |
| `plan-execution`             | `9fba6da` | **the work branch**, and the only one that lands on `main`                  | 0                         | 0         | 2026-12-30, "docs: the branch inventory..."                                    |
| `part0-gates`                | `ff44235` | lane branch: the gate plumbing (concurrency groups, register, verdict jobs) | 4                         | 1         | 2026-12-30, "fix(register): the run-nowhere list names..."                     |
| `part2-install-import`       | `6e6c967` | lane branch: Part 2, install and import                                     | 2                         | 6         | 2026-12-30, "test(api): the staged pipeline's workbook..."                     |
| `part3-one-number-for-money` | `d08305b` | lane branch: Part 3, one number for money                                   | 2                         | 0         | 2026-12-30, "feat(purchases): input VAT is captured at..."                     |
| `part6-installer-machine`    | `b307586` | lane branch: Part 6, the installer on another machine                       | 5                         | 6         | 2026-12-30, "docs(ddi): the gate is not a build-time c..."                     |
| `api-gate-record`            | `7ec549d` | record branch, written by CI                                                | 4                         | 48        | 2026-12-29, "chore(gates): the API gate claims 9fba6da..."                     |
| `contrast-record`            | `3b0322d` | record branch, written by CI                                                | 13                        | 57        | 2026-12-29, "chore(gates): the contrast repeat verdict..."                     |
| `release-record`             | `04644e1` | record branch, written by CI                                                | 3                         | 6         | 2026-12-29, "chore(gates): the release record for 9fba..."                     |

No branch is abandoned and none is deleted. The lane branches are work in progress off
`plan-execution`; each lands through the execution lane rather than being pushed to `plan-execution`
by its own lane, because two lanes pushing one branch cancel each other's gate runs.

## The three record branches, and what a verdict is not

`gate-verdicts/README.md` on `release-record` defines both refs' contents, and this file follows it
rather than counting files:

- `api-gate-record` is written by `gate-image.yml` through `apps/api/scripts/record_gate_verdict.py`.
  At this reading it holds **one certificate** - `gate-verdicts/2cc4cc87595786a585ddbf8f4be14fa45556ac5c.green.txt`,
  a full green sweep of the baseline commit - and **three claims**:
  `gate-claims/8efdf95f...claim.txt`, `gate-claims/9fba6da0...claim.txt` and
  `gate-claims/d4f08aa4...claim.txt`. A claim says a run is in flight. It is not a verdict, it is not
  a certificate, and a reader who counts claims as verdicts reports three sweeps that never finished.
- `contrast-record` holds the contrast repeat verdicts, one record-only commit per sha.
- `release-record` is written by `release-record.yml` and holds `gate-verdicts/release-<sha>.md`: the
  five design-register rows with the exit code of each row's own command. Three at this reading -
  `release-8f98a4b6...`, `release-428bfb78...`, `release-9fba6da0...`.

All three are force-pushed by design: a record is a chain of verdicts, each a record-only commit whose
parent is the previous head. A merge into any of them would put a tree nobody measured underneath a
verdict that says it was measured. They are kept, never deleted, never merged.

## Tags

There are none. `git ls-remote --tags origin` returns nothing, so nothing has died because a tag
pointed at a closed repository - the failure mode task ١.٤ was written for does not exist here. The
other half of that fact is worth writing down: the product has no release tag at all, so "which
version is a pharmacy running" cannot be answered from the repository today. That is a gap, not a
defect of this file, and it is not closed by inventing a tag for a tree nobody has shipped.
