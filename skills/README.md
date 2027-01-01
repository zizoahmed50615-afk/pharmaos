# skills/

The skill families the owner made part of how this programme works. They live in the repo so a
fresh sandbox reads them instead of a chat message it never saw.

## design-hillclimb/

`design-hillclimb/SKILL.md` - the blind A/B round method. A council of independent image-capable
models scores screenshots against a shared brief, the lane fixes what they find, and a fix that
loses is reverted.

A lane must use it for any screen whose acceptance is a design score: establishing a baseline,
running a round, and reporting verdicts. A lane never scores its own work, never fills a missing
council seat itself, and never substitutes a model silently.

Source: https://github.com/amElnagdy/design-hillclimb, `skills/design-hillclimb/`, copied verbatim
including its LICENSE. Its `evals/` directory is the one part not copied: those cases judge this
skill, and a builder that can read the case it is judged by is not being judged. They live in a
private repository the judging agent reads, and `check:holdout` fails if any of their paths appears
here again. `docs/design-rounds/holdout.md` says what that separation is and what it is not.

## the delegate skills

One skill per coding-agent CLI - `codex-delegate`, `claude-delegate`, `cursor-delegate` and the
rest - plus `delegate-setup` which configures them. Each says how to hand a coding task to that
CLI, how to review the diff it returns, and that the commit is landed by the lane, not by the
delegate.

A lane uses one of them when it splits work across implementers: one delegate per task, the lane
reviews every diff, and the lane lands what passes. It does not let a delegate land its own work.

Source: https://github.com/amElnagdy/delegate-skills, `skills/`, copied verbatim including each
skill's scripts. That repo's LICENSE is at `skills/DELEGATE-SKILLS-LICENSE`.

## grilling/

`grilling/SKILL.md` - the interview that settles a decision before work starts: map it as a design
tree, ask the whole frontier of open questions in one round with a recommended answer under each,
look up every fact yourself, and take the technical decisions under the owner's standing delegation
instead of parking the work on a question.

A lane uses it when a plan or a screen has decisions that hang off each other, and not for a request
whose path is already settled. It never asks for a fact it can read, and it never fills a decision the
owner owns with a guess.

Source: https://github.com/mattpocock/skills, `skills/productivity/grilling`, MIT, adapted rather than
copied: the source's confirm-first ending is replaced by the owner's standing delegation (take the
decision by the long-term-best rule, record it as a Ruling, ask only what only he can answer).
`docs/agent-skills-review.md` records what was taken and what was left.

## gate-red-diagnosis/

`gate-red-diagnosis/SKILL.md` - how a red chunk is localized: the chunk's own output before the test,
the gate's own database instead of a clean one, the fix narrowed to what the test owns, and a proof that
seeds the failing condition and inverts before the whole chunk is run in its order.

A lane uses it the moment the API gate names a chunk and its first failing test. It does not re-run a red
under a cause already known, and it does not report a file as fixed on the strength of that file passing.

Source: this repository's own record, 31 December 2026 - the three reds on chunk 140 (#40, heads
`66cac61`, `90a6812`, `9422662`) and the extension ordered into `apps/api/scripts/check-test-isolation.py`.
Nothing copied; the doctrine it leans on is already in `apps/api/scripts/gate-api.sh`'s header, and the
skill points there rather than restating it.

## merge-containment/

`merge-containment/SKILL.md` - the per-file measurement that decides which open PR is inside which, the
order that follows from it (superset first and alone, subsets closed as superseded with the carrying sha
named), and the re-measurement after every push, because the verdict has a timestamp.

A lane uses it when more than one open PR touches the same files, before it orders a merge or closes a PR
as superseded. It never merges a subset after its superset, and it never reports a PR as superseded from a
title, a size or an older diff.

Source: this repository's own record, 31 December 2026 - #38, #39 and #40 on the night of the queue: the
diff that decided the order at 19:11, and the re-measurement at 21:25 that changed the sentence from
identical to carried and amended. The block in the skill was run on those three refs against base 583a6fe,
and its output is quoted in the skill.

## instrument-audit/

`instrument-audit/SKILL.md` - ten questions asked of a gate, a record, a report row or a check before its
answer is trusted, each one paid for by an instance from the night of 31 December 2026, and the repair
that follows: the sentence and the exit made one function, the measured number in the record, the plant,
the row in `gates-can-fail.json`, and the line saying what the pass does not mean.

A lane uses it before it trusts a green it did not watch go red, when it writes a gate, a record or a
report row, and when a report's own notes contradict its summary. It is not `claim-review`: that verifies
another lane's claim about a change, this audits the instrument that produced the answer.

Source: this repository's own record, 31 December 2026 - seven instances in one night, named in the skill.
Its subjects already have homes in the tree (`check-gate-manifest.mjs`, `check-skills.mjs`,
`plant-audit.json`, `gates-can-fail.json`), and the skill names them instead of repeating them.

## change-spec/

`change-spec/SKILL.md` - the spec for one plan issue, written before the issue opens. It carries the
file-at-a-glance skeleton (`docs/changes/<TASK-ID>.md`), three moves - SPECIFY, ANALYZE, CONVERGE -
and a common-failures table.

A lane must use it before starting a plan issue and again before reporting that issue done: the spec
is the source of intent, the code is judged against it, and the converge table with one evidence line
per requirement is what the report carries. It never rewrites the spec to match the code: a gap is a
follow-up task appended to the same file, and an improvement the spec did not foresee is an amendment
naming the old text, the new text and the reason.

Source: https://github.com/github/spec-kit at `571736d3`, MIT, adapted rather than copied. Upstream
stops and waits for a human to approve the spec; that gate is replaced by the owner's standing
delegation - take the decision, record it under Decisions with its reason, and stop only for money,
his accounts or identity, or a product rule he owns. The rest of upstream's apparatus is left behind
deliberately: a second plan beside `docs/erp-plan-v5.md` and the V3 roadmap would be a second
authority, and this repo's gates, ratchets and V3-11 Gate 1 are already stricter than what the
toolkit ships. `docs/agent-skills-review.md` records that judgement.

## claim-review/

`claim-review/SKILL.md` - the independent verifier lane: fix the ref, read the artifact rather than the
summary, take the contract from the spec, prove by experiment (invert a condition, read the state
before and after, ask about the failure path, run the gate yourself), label every finding by severity,
and end with what was not checked.

A lane must use it on any change it did not write before that change is reported done. The author's
own converge table is the claim under test, not the evidence for it.

Source: https://github.com/addyosmani/agent-skills at `abeb209c`, v0.6.22, MIT, adapted rather than
copied: the two upstream skills it draws from (`code-review-and-quality`, `doubt-driven-development`)
are merged into one lane with this repo's severity vocabulary and its rule that a report without a
"what I did not check" line is incomplete.

## find-skills/

`find-skills/SKILL.md` - how a lane looks for an installable skill before writing a capability from
scratch: name the domain, name the specific task, ask whether the task is common enough that one
exists, check the ecosystem's leaderboard before searching, and read the candidate's own file before
adopting any of it. The rule that decides is this repository's: a candidate is judged against what the
tree already has, and refused when the tree is stricter.

A lane uses it before it writes a capability from scratch, and when the owner sends a skill to adopt. It
installs nothing: adoption here is a file under `skills/`, a section in this file naming the source and
what was adapted, and a line that loads it. Anything else is a download.

Source: https://github.com/vercel-labs/skills, `skills/find-skills/SKILL.md`, MIT - the LICENSE at that
repository's root reads "Copyright (c) 2026 Vercel, Inc." and was read from the repository, not assumed
from its description. Adapted rather than copied: upstream's subject is installing skills (`npx skills
add`, `npx skills update`, a plugin directory), and none of that activates here, so what was kept is the
discovery order and the rule that an update replaces local edits, while upstream's evaluation criterion
(install counts, stars, audit badges) is replaced by this repo's - the tree is the judge, and a candidate
loses to anything already here that is stricter. `docs/agent-skills-review.md` records why a plugin is
not a capability here.

## the pharmaos-* skills

The owner's specification, sent 1 January 2027, for the skills a remediation task runs on: few, exact,
each with a trigger, explicit limits and a checklist. The six below are the minimum he asked for. The
four conditional ones he listed after them (`pharmaos-excel-catalog-import`,
`pharmaos-arabic-rtl-frontend`, `pharmaos-windows-licensing-printer`, `pharmaos-secrets-history`) are
not written yet: each lands when the files it covers are first touched, so a skill does not arrive as a
document about work nobody is doing.

All six carry the same golden rule at the top, in his words: a fix that would change commercial
behaviour - pricing, tax, stock, permissions, licensing - stops immediately and comes back as an owner
decision. The agent fixes quality and security; it does not invent business rules.

### pharmaos-pr-merge-gates/

`pharmaos-pr-merge-gates/SKILL.md` - branch from current main, atomic commits, the branch up to date and
re-verified on the head that will actually merge, and a merge only when every required check is green on
that head, then main watched at the merge sha.

A lane loads it before it creates a branch, commits, opens a PR or merges. It never merges on pending or
red, never bypasses an admin rule, and never treats a green on the branch as a green on main. It defers
the ordering of several open PRs to `merge-containment/`.

Source: the owner's specification, Telegram 1 January 2027 02:19 (EET), skill 2. Its named base was a
branch that had already merged (`fix/toast-band-class`, now `da4ebfb` through PR #42), so the rule is
written against current main rather than against that branch.

### pharmaos-audit-remediation/

`pharmaos-audit-remediation/SKILL.md` - Phase 0 before the first edit (the clean tree, the sha, every tool
with its number and its exit code, pre-existing reds listed separately), then one ledger row per finding:
evidence that it exists, a test that reproduces it, the fix, the same test green, or the words
`checked - not present`.

A lane loads it at the start of any task that fixes what a scan or a review found. It never fixes a
finding it has not verified exists, never closes a row without a test, and never bundles an unrelated
cleanup. It defers a red chunk to `gate-red-diagnosis/`, a green it did not watch go red to
`instrument-audit/`, and the review of its own report to `claim-review/`.

Source: the owner's specification, skill 1.

### pharmaos-testing-static-analysis/

`pharmaos-testing-static-analysis/SKILL.md` - reproduce first (a test that fails for the named reason),
characterize before a risky refactor, and the static tools as this tree wires them: the ruff ratchet,
black as the formatter of record, bandit findings arriving as ruff's `S` rules, the mypy ratchet, and the
OSV scan beside pip-audit.

A lane loads it before writing a test, fixing a flaky one, or clearing a lint or complexity finding. It
never deletes, skips or weakens a test to reach green, never widens an ignore or a ratchet, and never
hand-edits a lockfile. It records that radon is not wired in this tree rather than pretending it is.

Source: the owner's specification, skill 6, plus this tree's own record: `TESTING-STANDARD.md`,
`CONTRACT.md`, `apps/api/pyproject.toml` and the 22 Dec measurement that `ruff format` disagrees with
black on 153 files.

### pharmaos-fastapi-security/

`pharmaos-fastapi-security/SKILL.md` - branch isolation through `branch_scope_guard`, IDOR and
mass-assignment checks, the JWT algorithm pin, client-safe errors, capped uploads and log hygiene, each
pointed at the module in this tree that already implements it.

A lane loads it before touching a router, a dependency, auth, permissions, an upload or logging. It never
adds a second way to authenticate, never widens a branch scope to make a test pass, and never disables a
security rule in `pyproject.toml` without a written reason beside it.

Source: the owner's specification, skill 3.

### pharmaos-postgres-migrations/

`pharmaos-postgres-migrations/SKILL.md` - never edit an applied migration, a new 14-digit number unique
across the tree, a paired down file in `packages/db/downs/`, and up / down in reverse / clean / re-up
proven from an empty database and from an upgraded one.

A lane loads it before any schema, seed, model or heavy-query change. It never renumbers an applied
migration, never ships a seed with a known password, and never raises the collision ratchet.

Source: the owner's specification, skill 4, measured against the tree: 262 up files, 263 down files,
`packages/db/scripts/verify-up-down.sh`, `apps/api/src/pharmaos_api/migrations_runner.py`.

### pharmaos-money-pos-invariants/

`pharmaos-money-pos-invariants/SKILL.md` - the five invariants and where each lives: whole piastres with
`ROUND_HALF_UP` in `money.py`, the Egypt business day in `timeutil.py`, the counter-table document number
in `numbering.py`, idempotent money actions through `idempotency.py`, and one rounding rule across
invoice, returns and reports.

A lane loads it before touching invoices, payments, returns, stock, sessions or a financial report. It
stops for an owner decision instead of choosing a price, a tax rate, a loyalty value or a threshold, and
it proves a money change with the row before and the row after rather than with a passing suite.

Source: the owner's specification, skill 5.
