# AGENTS.md

For any agent working in this repository - Claude, Codex, a lane writer, a reviewer, whoever is holding the
keyboard. `CLAUDE.md` is the project guide: what the product is, the domain rules, the stack. This file is how
work is done here, and it is short on purpose. Everything below is enforced by something in the tree, and each
rule names the file that enforces it rather than restating it.

## The loop

1. **Understand** the request before touching anything: what the person wants to be true when this is over.
2. **Inspect** the tree. Read the code the change lands in, the tests that guard it, and the gates that will
   judge it. A change written before the gate is read is a change that arrives red.
3. **Plan** in small steps, and say what each step proves.
4. **Implement small.** One understood change beats two that interact. If a change surfaces a second finding
   you do not understand yet, revert the first and report both.
5. **Verify** locally, by the command that owns the fact - not by reading the diff and deciding it looks right.
   A red chunk is localized before it is fixed (`skills/gate-red-diagnosis/SKILL.md`), and a green you did
   not watch go red is audited before it counts (`skills/instrument-audit/SKILL.md`).
6. **Review** the result against the request, and against the gates, before it goes anywhere.
7. **Report** what changed, what was measured, and what was not. A number you did not measure does not go in
   the report.
8. **Specify** for a plan issue: read `skills/change-spec/SKILL.md` before starting it, and converge against
   `docs/changes/<TASK-ID>.md` before reporting it done. The spec is the intent and the code is judged against
   it, never the other way round.
9. **Be claim-reviewed.** A change is reviewed by a lane that did not write it, against
   `skills/claim-review/SKILL.md`, before it is reported done. The author's own converge table is the claim
   under test, not the evidence for it.

## Definition of Done

A change is done when all of these are true, and not before:

- The tree builds and type-checks, and the suites that own the touched area pass.
- Every gate whose subject the change widened is green on the tree that will land, and the gate was proved able
  to fail before it was trusted green.
- A visual change has frames at both widths, inspected, not just rendered.
- Anything not measured is named as not measured, with the reason.
- The commit message says what was wrong, what the fix is, and the evidence - commands, outputs, ids.

## Rulings

> **A decision taken without asking is written down as a Ruling.**
> `Ruling: <what you decided> - <why> - <what it costs if wrong>`.
> The owner's standing delegation is that technical decisions are taken for him by the long-term-best rule; a
> ruling nobody wrote down cannot be reviewed, and a lane that asks instead of deciding has spent the thing the
> delegation was for. (`skills/grilling/SKILL.md`.)

## Three rules above the rest

**NO CLAIM WITHOUT EVIDENCE.** Every statement in a report, a commit message or a gate row is a measurement or
it is labelled as a guess. A success line is the command's own output; "no complaint" is not a success line. A
gate that printed `78` or `NOT MEASURED` has not passed - it declined to judge, and it is reported as such.

**NO PUSH WITHOUT A CERTIFICATE.** The API gate certifies a sha on a machine that is not yours: it writes a
verdict to the `api-gate-record` ref, and the verdict names the sha it measured. A push is a fast-forward of a
tip that a certificate names. A proof attached to another tree is worse than no proof, because it reads as one.

**A GATE MUST BE PROVED ABLE TO FAIL BEFORE IT IS TRUSTED GREEN.** Plant a violation inside the gate's own
subject, watch it go red for the right reason, revert, watch it go green. A gate that has never said no is a
gate nobody has tried to defeat, and it is counted that way rather than as coverage.

## Standing orders in this repository

**A QUEUE LANDS BY CONTAINMENT.** When more than one open PR touches the same files, measure which is
inside which and land the superset alone; a subset is closed as superseded with the carrying sha named,
never merged after it (`skills/merge-containment/SKILL.md`).

**A CAPABILITY IS LOOKED FOR BEFORE IT IS WRITTEN.** Before a lane writes a capability from scratch, it
checks whether an installable skill already exists for that task and judges the candidate against what
the tree already has; a candidate that is less strict than a gate, a ratchet, a standard or a ruling
here is refused, and adopting one means a file under `skills/`, a section in `skills/README.md` and a
line that loads it - never an installer (`skills/find-skills/SKILL.md`).

- **Commit and push as part of the work.** The template rule that forbids a commit or a push without an
  explicit request does not apply here: the repository owner's standing orders override it. You commit when a
  change is proved, and you push by fast-forward onto a proven tip.
- Never push to the legacy repository. Never commit to `main` except by fast-forward on a proven tip.
- Never cherry-pick another lane's commits: replay with `git rebase --onto` so the lane's own commit stays its
  own. Never rewrite a lane's commit message.
- Never hand-edit a gate verdict, a baseline or a ratchet upward. A ratchet only goes down; a stale ceiling is
  the tree asking to be re-measured, not a number to raise.
- Never hand-edit a generated file: run the generator (`apps/web/scripts/register-header.mjs --write` and its
  siblings) in the same commit as the change that moved it.
- Do not add `--no-verify` to a gate. Do not author holdout content.

## The skills a remediation task loads

Load these in this order before an audit, a remediation or a merge. They are files in this tree, not advice,
and `skills/README.md` says what each owns and which existing skill it defers to.

1. `skills/pharmaos-pr-merge-gates/SKILL.md` - before a branch, a commit, a pull request or a merge.
2. `skills/pharmaos-audit-remediation/SKILL.md` - at the start of a findings task, before the first edit.
3. `skills/pharmaos-testing-static-analysis/SKILL.md` - before a test, a refactor or a lint fix.
4. `skills/pharmaos-fastapi-security/SKILL.md` - before a router, auth, permissions, an upload or logging.
5. `skills/pharmaos-postgres-migrations/SKILL.md` - before any schema, seed, model or heavy-query change.
6. `skills/pharmaos-money-pos-invariants/SKILL.md` - before invoices, payments, returns, stock, sessions or a
   financial report.

Four more load only when the touched files require it - catalog import, the Arabic RTL frontend, the Windows
installer and licensing, and secrets and history - and each is written when the files it covers are first
touched (`skills/README.md`).

## Where the rules live

| What | File |
| --- | --- |
| What runs before a push, and in what order | `tools/preflight/pre-land.sh`, `tools/preflight/ci-local.sh`, `tools/preflight/push.sh`, `tools/preflight/push-guard.sh` |
| The register of every gate and what each one measures | `apps/web/scripts/gate.mjs` (header regenerated by `apps/web/scripts/register-header.mjs`) |
| Which gate runs where, and which run nowhere | `tools/design-rules/check-gate-manifest.mjs`, `tools/design-rules/gates-run-nowhere.json` |
| Which gates are proved able to fail | `tools/design-rules/plant-audit.json`, `tools/design-rules/gates-can-fail.json` |
| The suite's known findings, which may only fall | `tools/design-rules/rescued-guards.baseline.json` |
| The dictionary keys every `t()` call must name | `tools/design-rules/check-token-params.mjs`, `tools/design-rules/token-params.ratchet.json` |
| The API gate's certificate and its record | `.github/workflows/gate-image.yml`, `apps/api/scripts/record_gate_verdict.py`, ref `api-gate-record` |
| Claims made and withdrawn, with the reason | `WITHDRAWN.md` on the `api-gate-record` ref, beside the verdicts it explains |
| The measured defects this project has already paid for | `docs/findings/` |
| The plan being executed, part by part | `docs/erp-plan-v5.md` |

If a rule above and a gate disagree, the gate is the measurement and this file is the intent: fix one of them in
the same commit, and say which one you moved.
