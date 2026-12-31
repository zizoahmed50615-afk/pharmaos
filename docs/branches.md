# The branches: what each one holds, and what should happen to it

> **Landing note, 31 December 2026, 09:37 EET.** This is the ledger measured at 09:31-09:35 EET against
> `main` = `e05836e187fe462aafc325815a1a061035d2f781`, 47 heads. The file is a snapshot by its own
> construction - the dispositions are what does not expire, and the counts are re-measured by the four
> commands in the method block rather than quoted from here. `main` moved again the same morning (#17 ->
> `80d30c85`, and the merges behind this one), which is why the note names the sha the numbers belong to
> instead of implying they are current.

**Read from the API and the remote at 2026-12-31 09:31 EET.** `main` is `e05836e1` (2026-12-31 Merge pull request #19 from zizoahmed50615-afk/docs/governance-documents). Method, so this can be
repeated exactly:

    git fetch --prune origin '+refs/heads/*:refs/remotes/origin/*'
    git rev-list --left-right --count origin/main...origin/<branch>   # first number = behind, second = ahead
    git cherry origin/main origin/<branch>                            # '-' landed under another sha, '+' not landed
    git diff --name-only origin/main...origin/<branch>                # files the branch would bring

**47 branch heads and 3 tags.** `main` moved at least four times tonight; a ledger without this
timestamp is a claim about a remote that no longer looks like that. Nothing in this file deletes,
merges or forces anything: it is a document for the writer.

## What carries work main does not have

17 branches carry at least one commit that exists nowhere else. Ranked by what it would cost to
lose, not alphabetically. `unlanded` counts commits whose patch is not in `main` under any sha;
`landed` counts the ones that already are.

| branch | unlanded | files | what it carries | disposition |
| --- | ---: | ---: | --- | --- |
| `ledger-design-v3` | 14 | 1 | 14 `docs(ledger)` commits against one file; the document says NOT APPROVED | **archive**: design input only; the document says NOT APPROVED; 2.0 needs an accountant-approved posting matrix first |
| `fix/api-gate-fresh-states` | 7 | 4 | `check:api-gate-fresh` telling three states apart (`4d7274a1`, `b7db5601`), one definition of a certificate (`2c781e2b`), the red arm proved by its own self-test (`48e3da39`, `2131aa32`), plus one more | **merge candidate**: gate freshness, level with main |
| `part5-period-lock` | 6 | 7 | six evidence records and merge notes for parts 3, 5 and 10 (`2909d995`, `55b99344`, `81331515`, `8135e3df`, `8ba5fff8`, `e7853a1b`) | **merge candidate**: evidence records; land or archive, do not leave ambiguous |
| `ledger-design` | 5 | 1 | 5 `docs(ledger)` commits, the earlier line of the same design | **archive**: design input only; the document says NOT APPROVED; 2.0 needs an accountant-approved posting matrix first |
| `gate/aggregate-verdict` | 4 | 13 | the aggregate fix itself: `c5c8dfea` "The register's aggregate asks the question its name asks: is every row in the union a pass", `0155ce23` "The verdict cannot be green over a register that measured nothing", `b29e1bb4`, `fc2d676c` | **merge candidate**: it is the fix the aggregate rule asks for and it is level with main |
| `item6/refusal-sentence` | 4 | 17 | the same three as `fix/opening-round5` plus `bf33acf4` "A refused opening figure names the shelf, the field and the difference" | **merge candidate**: same three commits as `fix/opening-round5` plus one |
| `fix/opening-round5` | 3 | 14 | SEC-02 main protection (`201bb2ec`), the opening screen's capital (`ea28f517`), the toast band (`990c9664`) | **merge candidate**: shares three commits with `item6/refusal-sentence`, so the two land together or one is dropped |
| `part0-gates` | 3 | 8 | the gate recorder and its guard tests (`eb44d0a8`, `d7c0916e`, `c0875902`) | **merge candidate**: Part 0 gate recorder |
| `chore/plant-mechanism` | 2 | 4 | the plant mechanism for the API suite (`e78458d2`) and the barrier against a planted run inside the gate (`a4236984`) | **merge candidate**: it is the plant mechanism the aggregate rule names as P2 and P3 |
| `chore/wire-migration-count` | 1 | 1 | `5f958cd1` row 6.11's check runs in a required context | **merge candidate**: one commit, a required context |
| `cutover/part7-real-file` | 1 | 7 | `158cee39` cutover part 7: a saved map per exporter, batch-level reconciliation, a Hijri date refused | **merge candidate**: shares `158cee39` with `switch-day/part8-runbook` |
| `docs/roadmap-v4` | 1 | 1 | `3b4ad265` "The V4 roadmap is the governing document from here, byte-for-byte" | **merge**: the owner's decision; V4 is the governing roadmap and this commit is what brings it into `main` (PR #11, queued ahead of #16) |
| `fix/dialog-inert-background` | 1 | 3 | `ece862f5` a dialog takes the page behind it out of reach | **merge candidate**: one commit |
| `part5-documents` | 1 | 6 | `2c7da2b0` the switch figures are exportable | **merge candidate**: one commit |
| `periods-harness` | 1 | 2 | `0cfc95b6` the periods states read the dictionary | **merge candidate**: one commit |
| `periods-states-fix` | 1 | 4 | `d04ea3ed` three periods states that guarded nothing | **merge candidate**: one commit |
| `switch-day/part8-runbook` | 1 | 9 | `158cee39` (shared with `cutover/part7-real-file`) plus the switch-day runbook | **merge candidate**: shares `158cee39` with `cutover/part7-real-file` |

Two of those needed a decision. Both are taken, and neither was a branch action in this document:

- **`docs/roadmap-v4` merges.** V4 is the governing roadmap: the owner sent it on 31 December (Telegram
  message 318119713) and the work has followed it since 03:55. Its one unlanded commit is what brings
  the document into `main`, and it goes in ahead of the baseline so the repository stops describing V3
  while the work follows V4. This ledger recorded the row as "keep, escalate" because which roadmap
  governs is the owner's decision, not a branch's; the decision is made and recorded here.
- **`fix/opening-round5` lands before `item6/refusal-sentence`.** They share three commits
  (`201bb2ec`, `ea28f517`, `990c9664`). `opening-round5`'s commits are tracked by sha in the
  opening-balances row, so they have an owner and a record; `item6`'s unique commit (`bf33acf4`) is a
  sentence change that rebases onto anything and is rebuilt on top. Neither lands now, because interface
  work is parked: this is an ordering recorded, not a task started.
- **`ledger-design-v3` is archived.** A file that says NOT APPROVED does not need fourteen commits of
  history landed behind it.

## What "merge candidate" means here, and what it does not

**A merge candidate is a statement about novelty and content: this branch holds commits `main` does not
have, and they look like work rather than noise. It is not a statement about safety, and nothing in
this ledger is called safe to land.**

The ledger reads refs. It does not run a gate, does not read a diff, and does not know whether the
branch's tree passes anything. What it *can* add is whether the repository already holds a verdict about
the exact head sha, because the gate's certificates are keyed by sha on the record refs. Measured at the
same read as the table above, for all 17 candidate heads:

| branch | head | green API-gate certificate for that head | any API-gate verdict | release record |
| --- | --- | --- | --- | --- |
| `chore/plant-mechanism` | `40a29884` | **yes**, recorded 2026-12-31T06:32:20Z, `234 of 234 chunks pass, 15 skipped` | yes | no |
| the other 16 | see table above | **no** | no | no |

So on the evidence the repository already holds, **one of the 17 heads has been measured and 16 have
not**. That is the honest state: not "16 are unsafe", but "16 have no verdict about their own tree, and
this ledger cannot manufacture one".

## What would make a candidate safe to land

Five things, in the order they bite, and what closes each:

1. **A green API gate on the tree that would land.** Either the head sha itself (as
   `chore/plant-mechanism` has) or the merge result, which is a different sha and needs its own sweep.
   Closed by: dispatching the API gate on the branch head, or landing to a scratch branch and sweeping
   the merge commit.
2. **A Design and quality verdict for that sha.** The design register is keyed by run, not by sha, so
   this means a run whose quarters measured that tree. Closed by: a design run on the head, or the
   landing commit's own run.
3. **The branch rebased or explicitly merged, so "ahead" is what actually lands.** Nine of the 17 are
   more than 300 commits behind `main` (six of those 468 or more); a merge of a 488-behind branch brings
   a tree nobody has swept, and the sweep would be of the merge commit, not of the branch.
   Closed by: rebase onto `main` (which changes every sha and re-opens 1 and 2) or a decided merge
   commit.
4. **Overlap resolved.** Three pairs share commits or files: `fix/opening-round5` with
   `item6/refusal-sentence`, `cutover/part7-real-file` with `switch-day/part8-runbook` (both carry
   `158cee39`), and `gate/aggregate-verdict` with `chore/plant-mechanism` (the same gate machinery).
   Closed by: the ordering decision, recorded above for the first pair.
5. **For anything touching gate machinery, a plant that proves the guard bites.** `gate/aggregate-verdict`
   and `chore/plant-mechanism` both change what a green means; landing either without the plant leaves
   the next reader trusting a colour. Closed by: `docs/register-aggregate-rule.md` P2 and P3, which is
   the requirement those two branches implement.

**A reader who takes a merge candidate for a merge is reading a ledger that did not say so.** If this
document is ever used to decide what to land, the answer is in the five lines above, not in the
disposition column.

## The three record refs are not work branches

`api-gate-record`, `release-record` and `contrast-record` are the gate's certificate store: written by
runs, keyed by the sha they measure, never merged (`gate-verdicts/README.md` on `api-gate-record` says
why). Their unlanded counts are record commits, not product work. `contrast-record` is an orphan ref
with no merge base against `main` at all, which is why its base reads `none`.

| ref | head | unlanded | files |
| --- | --- | ---: | ---: |
| `api-gate-record` | `68d4b27` | 181 | 150 |
| `release-record` | `0933b13` | 114 | 98 |
| `contrast-record` | `0ca07a8` | 108 | 0 |

## The full ledger

Every head on the remote, in one table. `base` is the merge-base with `main`; `behind`/`ahead` are
commits; `L`/`U` are landed-elsewhere and unlanded; `files` is how many files the branch would bring.

| branch | base | head | behind | ahead | L | U | files | last commit | disposition |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `api-gate-record` | `9fba6da0` | `68d4b27` | 488 | 181 | 0 | 181 | 150 | 2026-12-31 chore(gates): the API gate's verdict o | keep (record ref) |
| `release-record` | `8f98a4b6` | `0933b13` | 494 | 114 | 0 | 114 | 98 | 2026-12-31 chore(gates): the release record for e | keep (record ref) |
| `contrast-record` | `none` | `0ca07a8` | 545 | 108 | 0 | 108 | 0 | 2026-12-31 chore(gates): the contrast repeat verd | keep (record ref) |
| `ledger-design-v3` | `9fba6da0` | `8187dd6` | 488 | 14 | 0 | 14 | 1 | 2026-12-30 docs(ledger): the appendix carries all | archive |
| `fix/api-gate-fresh-states` | `dec17054` | `29d780c` | 30 | 8 | 0 | 7 | 4 | 2026-12-31 Merge main (dec1705) into fix/api-gate | merge candidate |
| `part5-period-lock` | `dbab1124` | `e7853a1` | 468 | 6 | 0 | 6 | 7 | 2026-12-30 chore(evidence): the record alone, at  | merge candidate |
| `ledger-design` | `9fba6da0` | `e8a1c08` | 488 | 5 | 0 | 5 | 1 | 2026-12-30 docs(ledger): the second review's list | archive |
| `gate/aggregate-verdict` | `e05836e1` | `fc2d676` | 0 | 7 | 0 | 4 | 13 | 2026-12-31 The record outlives the day it was tak | merge candidate |
| `item6/refusal-sentence` | `016d58a1` | `bf33acf` | 42 | 5 | 0 | 4 | 17 | 2026-12-31 A refused opening figure names the she | merge candidate |
| `fix/opening-round5` | `dec17054` | `6619391` | 30 | 5 | 0 | 3 | 14 | 2026-12-31 Merge main (dec1705) into fix/opening- | merge candidate |
| `part0-gates` | `a7bec12e` | `c087590` | 334 | 3 | 0 | 3 | 8 | 2026-12-30 fix(gates): a red sweep names its reds | merge candidate |
| `chore/plant-mechanism` | `38be6235` | `40a2988` | 12 | 5 | 0 | 2 | 4 | 2026-12-31 Merge remote-tracking branch 'origin/m | merge candidate |
| `cutover/part7-real-file` | `9fba6da0` | `6ffd35c` | 488 | 3 | 2 | 1 | 7 | 2026-12-30 fix(cutover): a supplier invoice date  | merge candidate |
| `switch-day/part8-runbook` | `9fba6da0` | `6707c5d` | 488 | 3 | 2 | 1 | 9 | 2026-12-30 docs(part8): the cashier one-pager, an | merge candidate |
| `fix/dialog-inert-background` | `dec17054` | `5cdd0b1` | 30 | 2 | 0 | 1 | 3 | 2026-12-31 Merge main (dec1705) into fix/dialog-i | merge candidate |
| `part5-documents` | `c8f60d34` | `4edd60f` | 486 | 2 | 1 | 1 | 6 | 2026-12-30 chore(db): the opening-balances migrat | merge candidate |
| `chore/wire-migration-count` | `e05836e1` | `5f958cd` | 0 | 1 | 0 | 1 | 1 | 2026-12-31 Row 6.11's check runs in a required co | merge candidate |
| `docs/roadmap-v4` | `016d58a1` | `3b4ad26` | 42 | 1 | 0 | 1 | 1 | 2026-12-31 The V4 roadmap is the governing docume | merge (owner's decision) |
| `periods-harness` | `e8df6e4d` | `0cfc95b` | 336 | 1 | 0 | 1 | 2 | 2026-12-30 fix(harness): the periods states read  | merge candidate |
| `periods-states-fix` | `f58cc528` | `d04ea3e` | 306 | 1 | 0 | 1 | 4 | 2026-12-30 fix(harness): the three periods states | merge candidate |
| `fix/nested-reads` | `2c146d23` | `6fd7bfb` | 145 | 7 | 7 | 0 | 8 | 2026-12-30 nested-reads: the pin names the tree t | ignore |
| `gates/no-gate-that-nothing-runs` | `121be66e` | `4816f5a` | 256 | 7 | 7 | 0 | 18 | 2026-12-30 style(audit): the pinned-amount commen | ignore |
| `cashier-announced-figure` | `1d61509d` | `0806693` | 249 | 5 | 5 | 0 | 6 | 2026-12-30 docs: merge note for cashier-announced | ignore |
| `installer-rehearsal-licence` | `027e9565` | `b844031` | 85 | 1 | 1 | 0 | 2 | 2026-12-30 style(api): the two files the queue ch | ignore |
| `month-close-5-3` | `f58cc528` | `c791d88` | 306 | 1 | 1 | 0 | 2 | 2026-12-30 feat(expenses): a closed day takes no  | ignore |
| `part0-gates-pre-rebase` | `d5512837` | `f71551d` | 462 | 1 | 1 | 0 | 2 | 2026-12-30 fix(gates): the slow chunk is split in | ignore |
| `part2-evidence` | `c95c279f` | `3b47425` | 474 | 1 | 0 | 0 | 9 | 2026-12-30 Merge remote-tracking branch 'origin/p | ignore |
| `part6-installer-machine` | `8d372308` | `c33ca64` | 479 | 1 | 1 | 0 | 5 | 2026-12-30 fix(part6): the install-day count stop | ignore |
| `part9-license-windows` | `121be66e` | `57521d0` | 256 | 1 | 1 | 0 | 5 | 2026-12-30 fix(license-cli): the issuer key is pr | ignore |
| `reds-52647466943` | `0b9d0597` | `71c87a7` | 423 | 1 | 1 | 0 | 6 | 2026-12-30 feat(opening balances): the branch's o | ignore |
| `chore/remove-workbook-derived-review-files` | `73bc8be3` | `73bc8be` | 40 | 0 | 0 | 0 | 0 | 2026-12-31 DATA-01: the governance provenance rec | ignore |
| `docs/governance-documents` | `2ac31e14` | `2ac31e1` | 1 | 0 | 0 | 0 | 0 | 2026-12-31 The dated reconciliation keeps its sna | ignore |
| `docs/integration` | `92bc9b08` | `92bc9b0` | 31 | 0 | 0 | 0 | 0 | 2026-12-31 Merge branch 'docs/governance-document | ignore |
| `docs/readme-truth` | `82a912f0` | `82a912f` | 41 | 0 | 0 | 0 | 0 | 2026-12-31 README: the catalogue is not CC0 and c | ignore |
| `fix-lane-reds` | `5db3fc01` | `5db3fc01` | 336 | 0 | 0 | 0 | 0 | 2026-12-30 fix(catalog): a placeholder barcode ca | ignore |
| `fix/theme-token-comments` | `7aa717b1` | `7aa717b` | 40 | 0 | 0 | 0 | 0 | 2026-12-31 Say in the gate's own header that comm | ignore |
| `gate/pr-tip-and-partition` | `623c260c` | `623c260` | 25 | 0 | 0 | 0 | 0 | 2026-12-31 The carry-back step survives a fixed e | ignore |
| `integration` | `425dc1e3` | `425dc1e` | 51 | 0 | 0 | 0 | 0 | 2026-12-31 the rig learns the first-login change, | ignore |
| `integration-9fba6da` | `5e2ef4d9` | `5e2ef4d` | 450 | 0 | 0 | 0 | 0 | 2026-12-30 fix(types): the announced-total subtra | ignore |
| `part2-install-import` | `6e6c9673` | `6e6c967` | 492 | 0 | 0 | 0 | 0 | 2026-12-30 test(api): the staged pipeline's workb | ignore |
| `part3-one-number-for-money` | `2eaf6b28` | `2eaf6b2` | 480 | 0 | 0 | 0 | 0 | 2026-12-30 fix(gate): the part 3 proof list names | ignore |
| `part4-privacy` | `6d808db4` | `6d808db` | 162 | 0 | 0 | 0 | 0 | 2026-12-30 fix(a11y): the retention table has a n | ignore |
| `plan-execution` | `425dc1e3` | `425dc1e` | 51 | 0 | 0 | 0 | 0 | 2026-12-31 the rig learns the first-login change, | ignore |
| `register/seven-rows` | `6858b0c5` | `6858b0c` | 158 | 0 | 0 | 0 | 0 | 2026-12-30 docs(register): the seven rows of 30 D | ignore |
| `tests/ops01-ops04` | `737025df` | `737025d` | 13 | 0 | 0 | 0 | 0 | 2026-12-31 Merge remote-tracking branch 'origin/m | ignore |
| `tests/ops02-ops03` | `57c82d96` | `57c82d9` | 20 | 0 | 0 | 0 | 0 | 2026-12-31 Merge remote-tracking branch 'origin/m | ignore |
| `tests/property-day` | `494e5ee3` | `494e5ee` | 7 | 0 | 0 | 0 | 0 | 2026-12-31 Merge remote-tracking branch 'origin/m | ignore |

## What this corrects in V3-2

1. **`plan-execution`.** V3-2 (roadmap line 1583) records that it was `identical` to `main` when checked.
   Now: `425dc1e`, 51 behind, **0** unlanded commits. It holds no work of its own, and the lesson holds
   in the other direction too: a branch that is behind holds nothing either.
2. **`ledger-design-v3`.** V3-2 (line 1584) says the visible difference is `docs/ledger-design.md` only.
   Measured: the diff is exactly 1 file, and the branch carries 14 commits. V3-2 is right about the
   file and understates the branch; its own text says NOT APPROVED.
3. **Branch count.** V3-2 does not count branches. There are 47 heads: 3 record refs, 44 work and lane
   branches, of which 27 carry nothing `main` does not already have.

Two stale names worth filing rather than chasing, both found while reading:

- `design-gates.yml` still lists `feat/enterprise-transformation` in its `push.branches`, and no such
  branch exists on the remote.
- `docs/erp-launch-plan-ar-v4.md` names the same branch and the commit `edc57afa` as its base.

## What this file cannot tell you

- **Whether a merge candidate is safe to land.** Each needs its own gate; this ledger reads refs, not
  diffs, and it does not run anything.
- **What a branch's commits do.** The one-line subjects are the commit messages, which are evidence of
  intent, not of effect.
- **Anything after the timestamp above.** `main` moved four times tonight; it will move again.
