# The branches: what each one holds, and what should happen to it

> **Landing note, 31 December 2026, 09:34 EET.** This file is the snapshot it says it is: measured at
> 03:26-03:28 EET against `main` = `016d58a1a4e99141d40397b0e9ff5d04bda41baa`. `main` has moved six times
> since (#15, #13, #14, #18, #19 and the merges ahead of this one), so the counts and the "ahead of main"
> column below are stale by construction and the file says so itself: "a snapshot with a timestamp, not a
> standing truth". The dispositions are the record this file exists to keep; the numbers are re-measured
> by the four commands in the method block. A reader who needs today's counts should run those commands
> rather than quote these.

**Measured 31 December 2026 at 03:26-03:28 EET.** Method, so this can be repeated:

    git fetch origin '+refs/heads/*:refs/remotes/origin/*'
    git rev-list --left-right --count origin/main...origin/<branch>     # first number = behind main, second = ahead
    git cherry origin/main origin/<branch>                              # '-' landed under another sha, '+' not landed
    git diff --name-only origin/main...origin/<branch>                  # files the branch would bring

`main` is `016d58a1a4e99141d40397b0e9ff5d04bda41baa`. The remote has **36 branch heads and 3 tags**.
The previous version of this file was measured against `plan-execution` on 30 December and listed nine
heads; it is replaced rather than appended to, because every number in it is now wrong.

Two branches moved while this was being measured (`fix/api-gate-fresh-states` at 03:24:12 and
`fix/opening-round5` at 03:25:13, both pushed from another lane), so this is a snapshot with a
timestamp, not a standing truth.

## The three record refs are not work branches

`api-gate-record`, `release-record` and `contrast-record` are the gate's certificate store, written by
runs and keyed by the sha they measure (`gate-verdicts/README.md` on `api-gate-record` explains why a
certificate lives on a ref and not on the branch). Their "ahead" counts are record commits, not product
work, and nothing in them should ever be merged. **Disposition: keep, never merge, never delete.**

| ref | head | ahead of main | what it holds |
| --- | --- | ---: | --- |
| `api-gate-record` | `fb9f098` | 142 | `gate-claims/` and `gate-verdicts/` for the API gate |
| `release-record` | `9f3edfa` | 107 | `gate-verdicts/release-<sha>.md`, the five design rows per sha |
| `contrast-record` | `59ff1af` | 102 | `contrast-stability/<sha>.json` |

## Every other branch

`landed` = commits whose patch is already in `main` under a different sha (`git cherry` `-`).
`unlanded` = commits `main` does not have in any form (`git cherry` `+`). Where `ahead` is larger than
`landed + unlanded`, the remainder is merge commits.

| branch | head | behind | ahead | landed / unlanded | last commit | disposition |
| --- | --- | ---: | ---: | --- | --- | --- |
| `integration` | `425dc1e` | 9 | 0 | 0 / 0 | 2026-12-31 00:57 | **ignore**: carries nothing main does not. V3-2 calls it a work branch; it is a stale copy. |
| `plan-execution` | `425dc1e` | 9 | 0 | 0 / 0 | 2026-12-31 00:57 | **ignore**: 0 unique commits. V3-2 says it was `identical` to main; that was true at the time and is now false in the other direction, it has fallen 9 behind and holds no work of its own. |
| `ledger-design-v3` | `8187dd6` | 446 | 14 | 0 / 14 | 2026-12-30 03:19 | **archive**: design input only. V3-2 is right that the visible difference is `docs/ledger-design.md` alone (1 file), but the branch is 14 commits and its own text says `NOT APPROVED` (`6592145`). Do not merge; 2.0 needs an accountant-approved posting matrix first (V3-11, Gate 2). |
| `ledger-design` | `e8a1c08` | 446 | 5 | 0 / 5 | 2026-12-30 02:31 | **archive**: same file, earlier line of the same design. Superseded by `ledger-design-v3` as a document; neither is approved. |
| `fix/api-gate-fresh-states` | `36709fe` | 0 | 5 | 0 / 4 | 2026-12-31 03:24 | **merge candidate**: the freshest lane and the only branch on level with main. 15 files: `check:api-gate-fresh` three-state logic, `SEC-02` protection note, opening-screen work. It needs its own gate before landing; this ledger does not merge it. |
| `fix/opening-round5` | `990c966` | 0 | 4 | 0 / 3 | 2026-12-31 03:25 | **merge candidate**: 14 files, the toast band and the opening screen. Overlaps `fix/api-gate-fresh-states` on 8 files, so the two must land in a decided order or one will conflict. |
| `part0-gates` | `c087590` | 292 | 3 | 0 / 3 | 2026-12-30 07:10 | **merge candidate**: 8 files, the gate recorder and its tests. This is Part 0 work that main does not have. |
| `part5-period-lock` | `e7853a1` | 426 | 6 | 0 / 6 | 2026-12-30 03:23 | **merge candidate**: 7 files, `evidence/launch/part-{3,5,10}` records plus a merge note. Evidence, not product code; land it or archive it, but do not leave it ambiguous. |
| `cutover/part7-real-file` | `6ffd35c` | 446 | 3 | 2 / 1 | 2026-12-30 03:52 | **merge candidate**: 7 files, the cutover cell refusals and the exporter map. One unlanded commit: the Hijri-date refusal. |
| `switch-day/part8-runbook` | `6707c5d` | 446 | 3 | 2 / 1 | 2026-12-30 01:35 | **merge candidate**: 9 files, the switch-day runbook and the cashier one-pager (docs only plus the cutover files it shares with `cutover/part7-real-file`). |
| `part5-documents` | `4edd60f` | 444 | 2 | 1 / 1 | 2026-12-30 02:46 | **merge candidate**: 2 commits, one already landed elsewhere, one migration renumber. |
| `periods-harness` | `0cfc95b` | 294 | 1 | 0 / 1 | 2026-12-30 05:57 | **merge candidate**: 1 commit, the periods harness reading the dictionary. |
| `periods-states-fix` | `d04ea3e` | 264 | 1 | 0 / 1 | 2026-12-30 06:18 | **merge candidate**: 1 commit, three periods states that guarded nothing. |
| `proof/enforced-path` | `d68e598` | 0 | 1 | 0 / 1 | 2026-12-31 03:09 | **ignore**: a single `PROOF:` commit testing `enforce_admins`. Its finding belongs in `docs/security/SEC-02-main-protection.md`, not in the product tree. |
| `cashier-announced-figure` | `0806693` | 207 | 5 | 5 / 0 | 2026-12-30 09:47 | **ignore**: all 5 commits are in main under other shas. |
| `fix/nested-reads` | `6fd7bfb` | 103 | 7 | 7 / 0 | 2026-12-30 15:59 | **ignore**: all 7 landed. |
| `gates/no-gate-that-nothing-runs` | `4816f5a` | 214 | 7 | 2 / 0 | 2026-12-30 09:29 | **ignore**: 2 patch-equivalent commits plus merges; nothing unlanded. |
| `installer-rehearsal-licence` | `b844031` | 43 | 1 | 1 / 0 | 2026-12-30 19:15 | **ignore**: landed. |
| `month-close-5-3` | `c791d88` | 264 | 1 | 1 / 0 | 2026-12-30 06:06 | **ignore**: landed. |
| `part0-gates-pre-rebase` | `f71551d` | 420 | 1 | 1 / 0 | 2026-12-30 03:37 | **ignore**: pre-rebase copy of landed work; the name says what it is. |
| `part2-evidence` | `3b47425` | 432 | 1 | 0 / 0 | 2026-12-30 02:52 | **ignore**: a merge commit of `part2-install-import`, which has 0 unique commits of its own. |
| `part6-installer-machine` | `c33ca64` | 437 | 1 | 1 / 0 | 2026-12-30 07:25 | **ignore**: landed. |
| `part9-license-windows` | `57521d0` | 214 | 1 | 1 / 0 | 2026-12-30 09:26 | **ignore**: landed. |
| `reds-52647466943` | `71c87a7` | 381 | 1 | 1 / 0 | 2026-12-30 06:01 | **ignore**: landed. |
| `part2-install-import` | `6e6c967` | 450 | 0 | 0 / 0 | 2026-12-30 01:26 | **ignore**: nothing main does not have. |
| `part3-one-number-for-money` | `2eaf6b2` | 438 | 0 | 0 / 0 | 2026-12-30 02:31 | **ignore**: nothing unlanded. |
| `part4-privacy` | `6d808db` | 120 | 0 | 0 / 0 | 2026-12-30 14:22 | **ignore**: nothing unlanded. |
| `integration-9fba6da` | `5e2ef4d` | 408 | 0 | 0 / 0 | 2026-12-30 01:49 | **ignore**: old integration copy. |
| `fix-lane-reds` | `5db3fc0` | 294 | 0 | 0 / 0 | 2026-12-30 05:11 | **ignore**: nothing unlanded. |

## What this ledger corrects in V3-2

1. **`plan-execution`.** V3-2 (roadmap line 1583) records that at the time of the check it was
   `identical` to main, and draws the right lesson ("do not assume unmerged work because of a branch
   name"). Reality now: it is 9 commits **behind** main and holds **0** unique commits. The lesson
   holds in the other direction too: a branch that is behind holds nothing either.
2. **`ledger-design-v3`.** V3-2 (line 1584) says the visible difference is `docs/ledger-design.md` only. Measured:
   the diff against main is exactly 1 file, and the branch carries 14 commits whose subjects are all
   `docs(ledger):`. V3-2 is right about the file and understates the size of the design: the document
   says `NOT APPROVED` and carries an appendix of review findings.
3. **Branch count.** V3-2 does not count branches. There are 36 heads, of which 3 are record refs and
   33 are work or lane branches; 15 of those 33 carry nothing main does not already have.

## What is unlanded, in one sentence

Eleven work branches carry at least one commit main does not have: `fix/api-gate-fresh-states` (4),
`fix/opening-round5` (3), `part0-gates` (3), `part5-period-lock` (6), `ledger-design-v3` (14),
`ledger-design` (5), `cutover/part7-real-file` (1), `switch-day/part8-runbook` (1), `part5-documents`
(1), `periods-harness` (1), `periods-states-fix` (1), plus `proof/enforced-path` (1, a probe). Nothing
in this file deletes, merges or forces anything.

## Two rules from the previous version that still hold

They were learned from two measured runs and are kept because they are about the gate, not about the
branch list:

1. **Dispatch and freeze.** A dispatch buys a measurement only if the branch is quiesced until the run
   claims it. Measured 30 December 2026: run `52780685087` was the dispatch of `34e55ea`, created
   15:27:10; its relevance job started 15:41:35, by which time main was `d28e7dab` (15:30:22). The run
   completed failure with no verdict for `34e55ea`.
2. **Docs and artifact commits go in before a dispatch, never during one.** A docs commit (`3dc6712`)
   landed while the design register ran for `17c35d9`; the run's verdict job printed "THIS RUN MEASURED
   NOTHING: superseded by 3dc67128... before the quarters ran".
