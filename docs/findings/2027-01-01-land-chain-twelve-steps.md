# The twelve steps of `tools/preflight/land.sh`, judged on what each one runs

Row ٠.٤ of `docs/erp-plan-v5.md` asks for every step whose group is narrower than its name to be fixed, and
names one: "step 6/9 in `land.sh`". This is the pass over all of them, written on 1 January 2027 against
`tools/preflight/land.sh` at `3e38721`. Each step is judged on **what it invokes**, not on its label; the
verdict is one of three, and they are kept apart on purpose:

- **correct** - the name describes the population it actually reads;
- **narrower** - the name is true of something smaller than it sounds, or the population is the batch rather
  than the tree;
- **cannot fail** - there is no input under which the step exits non-zero.

The denominator question is separate: every step now prints `N/12`. The chain used to print `N/9` for most
steps and `N/8` for two, so a reader counting lines in the log got a different total from the label; that is
fixed and is not counted as a finding below.

| # | Printed name | What it runs | Can it fail, and on what | Verdict |
|---|---|---|---|---|
| 1 | ruff ratchet | `apps/api`: `check_ruff.py --ratchet ruff.ratchet.json`, over its three TARGETS - `src`, `tests` and `../../tools/catalog-egypt` | yes - a finding above the ratchet | correct |
| 2 | web: eslint, tsc, i18n, copy register | `eslint` (apps/web, packages/ui/src, packages/db, packages/shared, tools), `tsc --noEmit` in apps/web, `check-i18n.mjs`, `check-copy-register.mjs` | yes - each of the four | **narrower**: the whole step runs only if the batch touches `apps/web/`, `tools/`, `packages/` or `eslint.config.mjs`, and the typecheck reads `apps/web` only, so a batch that changes `apps/api` alone is never type-checked against the web types |
| 3 | shell: every .sh parses | `bash -n` over `git ls-files --cached --others --exclude-standard '*.sh'`, printing the count | yes - a syntax error | correct (the whole tree, and it prints its denominator) |
| 4 | format: every owned file is formatted | `check-format.mjs` over `prettier-owned.json` | yes - an unformatted owned file | **narrower, corrected 1 Jan 2027**: `check-format.mjs` builds a `touched` set from `git diff --name-only HEAD`, `--cached` and `git ls-files --others --exclude-standard`, and fails on a touched file that is unformatted - so a NEW file this batch adds IS checked. What is unchecked is a file that arrives without this batch touching it and is not in `prettier-owned.json`: a stale unformatted file nobody's diff mentions |
| 5 | format: the API is black-clean | `black --check src tests` in `apps/api` | yes - an unformatted file | correct |
| 6 | lane handoff (database, port N) | `lane-handoff.sh`, six checks | yes - and it exits **78** when the two database checks cannot run | **narrower and mislabelled**: see below |
| 7 | the batch's own migrations (needs TEST_DATABASE_URL; NOT RUN without one), then the cross-file invariant guards (one of which needs a database) | `qa-cluster.sh migrate` (only with `TEST_DATABASE_URL`), then `run-invariant-guards.sh` | yes - a migration that will not apply, a broken invariant pair | correct in name; the migration half is skipped without a database and says so |
| 8 | the Python test files this batch touched (needs TEST_DATABASE_URL; NOT RUN without one) | `pytest` on the touched `apps/api/tests/test_*.py` | yes - a red touched test | correct - this is the row ٠.٤ defect already repaired: the name now states its condition |
| 9 | the UI test files this batch touched (vitest, no database needed) | `vitest run` in `apps/web` and `packages/ui` for the touched files; refuses when vitest is absent | yes - a red touched test, or vitest missing | correct |
| 10 | stage, then check the suite manifest names every test file in the tree | `git add -A`, then `check-suite-population.py` | yes - a test file in no chunk (it caught exactly that on PR #46) | correct, and it names the ordering that makes it correct |
| 11 | the cheap gate set (tsc, i18n, copy, permissions, three-states, manifest, contract, black) | `pre-push.sh`, which asks `gate.mjs --needs` and runs the cheap set | yes - any cheap gate red | **narrower**: the name lists eight gates and the script runs whatever `--needs` returns, and the whole step is skippable with `SKIP_CHEAP_GATES=1`, a skip that leaves no trace in the commit |
| 12 | commit, push, confirm | `git commit -F`, `rev-parse`, `push` to the current branch, `ls-remote` | yes - a failed commit or push | **narrower**: "confirm" prints the remote ref and never compares it to `$SHA`, so the last third of the name is a print, not a check |

## The one that matters: step 6 cannot pass on a tree with no database

Measured on `3e38721` with `TEST_DATABASE_URL` unset:

    $ env -u TEST_DATABASE_URL bash tools/preflight/lane-handoff.sh
    ...
    == 5/6 a new error code cannot arrive without a sentence (database)
    == 6/6 a guard refuses with its OWN SENTENCE rather than raising (database)
    NOT RUN: no TEST_DATABASE_URL. ...
    == lane handoff: 0 failed, 2 not run
    $ echo $?
    78

`land.sh` runs under `set -euo pipefail` and calls the script as a bare command, so **exit 78 aborts the
chain**. Steps 7 to 12 are then unreachable - including step 7's own branch written for that case:

    else
      echo "   no database: the batch's own migrations are NOT RUN, and the commit says so"

So the chain is written as though it tolerates having no database, and it does not: it stops two steps
before the line that explains it. The step's printed name promises "the touched tests will report NOT RUN",
and what happens instead is that the land dies.

That is not obviously wrong - "a check that cannot run has not passed" is the doctrine, and `lane-handoff.sh`
states it in its own header. What is wrong is that the chain says one thing in a name and does another, and
that the branch written for the no-database case can never execute. Either the chain requires a database and
should say so at the top, or step 6 should let 78 through to the steps that know how to report it. That
decision is the owner's, not this document's.

## Counts

Twelve steps, three verdicts, and one step that is correct in name and conditional in population:

- **correct, name and population agree: 6** - steps 1, 3, 5, 8, 9, 10.
- **correct in name, conditional in population: 1** - step 7, whose migration half runs only with
  `TEST_DATABASE_URL` and prints that it did not run. Its name does not overstate it; its population is the
  batch, and the batch may have no database.
- **narrower than their name: 5** - steps 2, 4, 6, 11, 12.
- **cannot fail: 0.** No step is pure output. The closest is step 12's "confirm", which is a print inside a
  step whose commit and push can both fail - so the step can fail, and the third of its name still does not
  check anything.

## What this document does not do

It does not reword a single name. Rewording a name to fit a narrow check is how a narrow check becomes an
invisible one, and row ٠.٤'s own text forbids it. Each narrower step above is recorded with what it does
cover; fixing them is separate work, and step 6 needs a decision before it can be fixed.

## This audit was checked independently, and three of its verdicts did not survive

Re-read against the code on 1 January 2027, after the fixes below landed. What follows is what the code says, not what this document said:

- **Step 4, verdict.** The document called the format step narrower because "a NEW yaml/md/css/json file is unchecked until somebody adds it". That is wrong in the code's favour: `check-format.mjs` builds a `touched` set from `git diff --name-only HEAD`, `git diff --name-only --cached` and `git ls-files --others --exclude-standard`, and fails on any touched file that is unformatted, so a file the batch adds is checked the moment it exists. The real gap is narrower: a file that arrives without this batch touching it and is not in `prettier-owned.json` is never looked at. Corrected in the row above.
- **Step 1, population.** The cell named `check_ruff.py --ratchet ruff.ratchet.json` and implied one population. `check_ruff.py` reads three TARGETS: `src`, `tests` and `../../tools/catalog-egypt`. The verdict was right; the cell understated what is measured.
- **Step 7, name.** Step 8's name was repaired to carry its condition - "(needs TEST_DATABASE_URL; NOT RUN without one)" - and step 7's was left claiming its migrations half unconditionally, although that half runs only with a database and its guards include one that needs one too. Corrected in the row above.

Two further things this audit asserted are now fixed in the chain rather than in this document: step 6 no longer aborts the land at its 78 (it records the abstention and carries on), and the chain's summary now names every step that did not run and refuses to call the run an all-clear, with an exit code that agrees with the sentence.

- **Steps 8 and 9, verdicts.** Both were called "correct". Both were narrower than their name until the rename fix: `land.sh` built its two populations with `awk '{print $2}'` over `git status --porcelain`, and a rename prints as `R  old -> new`, so `$2` was the OLD path - which no longer exists, so the `[ -f "$f" ]` filter dropped it. A renamed Python test file and a renamed UI test file were touched and skipped. Fixed by taking the path after the arrow (PR #49, commit `b341134`); from that commit both verdicts are correct, and before it neither was.

The verifier's reading named five unsupported verdicts and all five are above, each with the code that shows it.
