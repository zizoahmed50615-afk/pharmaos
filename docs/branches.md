# The branches, what each one holds, and who writes it

Part 1, task ١.٣ of `docs/erp-plan-v5.md`: the unique branches are archived, never deleted, and
their names collected in one file. Nothing here is a branch decision to put to the owner; it is the
inventory a reader needs before they push to the wrong one.

Measured with `git ls-remote --heads --tags origin` on 30 December 2026, 01:13 (Cairo). The two
record branches move on every gate run and `main` moves when `plan-execution` lands on it, so a sha
here is a reading, not a promise; `plan-execution`'s own head is not pinned because this file is
committed on it, and a sha naming the commit before this one is a reader trap.

| branch | head | what it holds | who writes it |
| --- | --- | --- | --- |
| `main` | `2cc4cc87` | The green baseline the plan's file:line numbers used to be read against before `plan-execution` overtook it. It receives `plan-execution` by fast-forward only, once every gate has completed green on the tip. | A person, at the end of a green gate run. Nothing else writes it. |
| `plan-execution` | not pinned here - this file ships on it | The work: the plan's rows, one commit per row where the row separates, with the plan document itself in `docs/`. | The execution lane, by ordinary push after `git fsck --no-dangling` and the local gates. |
| `api-gate-record` | `14a62d16` | Gate certificates: one record-only commit per API gate verdict, keyed by the sha the verdict is about. Not a code branch and never merged. | `design-gates.yml` and `gate-image.yml`, which force-push a record commit on top of the previous head. |
| `contrast-record` | `7c4dab7a` | The contrast repeat verdicts, one record-only commit per sha. Not a code branch and never merged. | `contrast-stability.yml`, which force-pushes a record commit; the workflow's own comment explains that the verdict is keyed by the sha it is about and nothing is written to the branch under test. |

## Task ١.١: every branch, and whether it is merged, unique or abandoned

Measured 30 December 2026, 01:16 (Cairo) with `git fetch origin '+refs/heads/*:refs/remotes/origin/*'`
followed by `git rev-list --count` in both directions and `git merge-base --is-ancestor`. 65 commits
are reachable from the four heads together.

| branch | state | unique commits | behind `main` | last commit |
| --- | --- | --- | --- | --- |
| `main` | merged into nothing, contains nothing unique of its own | 0 not in `plan-execution` | 0 | 2026-12-29, "fix(gates): a browser that will not attach is not a failing page" |
| `plan-execution` | **unique commits, active**: `main` is its ancestor (`git merge-base --is-ancestor origin/main origin/plan-execution` says yes), so it is 42 ahead and 0 behind - a fast-forward, not a merge | 42 | 0 | 2026-12-30, "chore(gates): part 0 - eight tasks..." |
| `api-gate-record` | **unique commits, not abandoned, never merged**: two gate certificates | 2 | 0 | 2026-12-29, "chore(gates): the API gate claims 8efdf95f before measuring" |
| `contrast-record` | **unique commits and diverged, never merged**: twelve verdicts on a base `main` has since moved past | 12 | 9 | 2026-12-29, "chore(gates): the contrast repeat verdict for 2cc..." |

No branch is abandoned: every one of the four either carries work that is not in `main` or is the
place a gate writes its verdict. Nothing is deleted. The only branch that is meant to land on `main`
is `plan-execution`, and it lands by fast-forward.

## Why the two record branches are kept rather than deleted

They are not abandoned work. CI writes to them on every run, and a gate that cannot find its
previous record reports NOT RUN rather than guessing - `contrast-stability.yml` carries the note that
a reader who finds no record file in the tree has found a decision, not a missing verdict. Deleting
either one would erase the only place a verdict for an older sha is written down.

Both are force-pushed by design: the record is a chain of verdicts, and a verdict is appended as a
record-only commit whose parent is the previous head. A merge into either would put a tree nobody
measured underneath a verdict that says it was measured.

## Tags

There are none. `git ls-remote --tags origin` returns nothing, so nothing has died because a tag
pointed at a closed repository - the failure mode the plan's task ١.٤ was written for does not exist
here. The other half of that fact is worth writing down: the product has no release tag at all, so
"which version is a pharmacy running" cannot be answered from the repository today. That is a gap,
not a defect of this file, and it is not closed by inventing a tag for a tree nobody has shipped.
