---
name: pharmaos-audit-remediation
description: >-
  Use when the task is to fix what a scan or a review found in this repository: Ruff, Bandit, Radon,
  pip-audit, a gate's defect list, or a written findings report. Records the Phase 0 baseline before
  the first edit, then holds every finding to one chain - evidence that it exists, a test that
  reproduces it, the fix, the same test green - or to the words "checked - not present".
---

# Audit remediation

A remediation branch is judged by what it can prove about the findings it names, not by how much it
changed.

> **THE RULE THIS FILE IS UNDER, the same one in all six `pharmaos-*` skills.** A fix that would change
> commercial behaviour - pricing, tax, stock, permissions, licensing - stops immediately and comes back
> as a decision the owner has to make. The agent fixes quality and security. It does not invent business
> rules, and a green branch that quietly changed one is worse than a red one.

## Use when

- A task says "fix the audit", "clear the findings", "get ruff / bandit / pip-audit to zero", or arrives with a scan report attached.
- You are taking over such a task and need to know what was measured before it started.
- Not for a red gate chunk. That is `skills/gate-red-diagnosis/SKILL.md`, and it runs first if a gate is red.

## Phase 0 - the baseline, before a single edit

Nothing is fixed before this is written down, because a "before" recorded after the first commit is a
memory. Record the command, the exit code, and the number each tool printed:

| What | Command |
| --- | --- |
| The tree | `git rev-parse HEAD`, `git log -1 --format='%H %s'`, `git status --short` |
| Python lint | `python tools/lint-rules/check_ruff.py --ratchet tools/lint-rules/ruff.ratchet.json` |
| Python format | `cd apps/api && python -m black --check src tests` |
| Types | `pnpm run check:api-types` (mypy strict ratchet, `tools/design-rules/api-types-budget.json`) |
| The API suite | `apps/api/scripts/gate-api.sh` (it builds its own cluster; quote collected / passed / failed) |
| The JS half | `pnpm run format:check`, `pnpm run lint`, `pnpm run typecheck`, `npx vitest run` |
| The register | `pnpm run check:all` (`apps/web/scripts/gate.mjs` declares every gate) |
| Advisories | `python tools/dependency_scan.py` (OSV) |

A step that cannot run on this machine is written down as not run, with the reason. `node_modules` is
absent from a bare clone, so typecheck, lint, tokens, labels, icons and vitest do not run there; that is
a row in the baseline, not a silent pass.

**Pre-existing reds are listed separately.** Each one gets its own line, its command and its output, and
it is not fixed inside this branch unless the task names it. A red inherited from the tree and fixed by
accident is a change nobody reviewed.

## The finding ledger

One row per finding, and the branch is not done until every row is closed:

```
finding | tool | file:line | the tool's own sentence | exists? | reproducing test | fix commit | verifying test | status
```

- **The tool's own sentence**, quoted. A paraphrase is not evidence that the tool said it.
- **exists?** is `yes` with the command that showed it, or `no` with the words `checked - not present`
  and the command that would have found it. `checked - not present` is a complete answer. It is not a
  gap, and it is never a reason to fix something else.
- **Status** is one of: fixed, checked - not present, blocked (one line saying on what), owner decision
  (see the rule at the top).

## The order for one finding

1. **Prove it exists** on the sha in the baseline. If the tool's output names a line, open that line.
2. **A test that fails for the named reason.** The failure message names the subject and the value
   (`TESTING-STANDARD.md` property 2). A test that has not been seen red is not evidence.
3. **The fix**, confined to the finding. No rename, no reflow, no "while I was here".
4. **The same test green**, and the tool's own command green, quoted.
5. If the defect is the kind a gate should have caught and no gate covers it, that is a finding of its
   own: report it. Do not wire a new gate in this branch without a plant (`skills/instrument-audit/SKILL.md`).

## Limits

- No fixing a problem whose existence was not verified. Not from a report's summary, not from a pattern
  that "usually" means the defect.
- No weakening, deleting, skipping or `--no-verify`-ing a gate, a test, a baseline, a ratchet or an
  ignore list to reach green. If a ratchet is in the way, the ratchet is the measurement and the code moves.
- No claiming a command ran. Quote the exit code and the tail of the output, or write that it was not run.
- No unrelated cleanup in a remediation commit. A second finding you do not understand yet: revert, and
  report both (`AGENTS.md`, the loop, step 4).
- No editing an applied migration (`skills/pharmaos-postgres-migrations/SKILL.md`).
- No installing a third-party skill for this work, whatever a marketplace says. A skill is code with
  instructions in it, and this repository's rules live in the tree.

## The report

A before/after table with the numbers each tool printed, the ledger with every row closed, the remaining
items with their written justification, and one line for what was not measured. A row that says "fixed"
with no test beside it is the claim this skill exists to stop.

## What this file does not own

`gate-red-diagnosis` localizes a red chunk. `instrument-audit` decides whether a green may be trusted.
`claim-review` is the lane that reviews this report without having written it, and its converge table is
the claim under test. `change-spec` is the spec for a plan issue. `skills/pharmaos-pr-merge-gates/SKILL.md`
owns everything after the branch is ready to land.
