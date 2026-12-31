---
name: change-spec
description: Spec-Driven Development for this repo. Write docs/changes/<TASK-ID>.md before a plan issue opens, analyze it read-only, then converge it against the tree before reporting done. Use when starting a task, when scope shifts mid-task, or when a change claims to be finished. Pairs with claim-review.
---

# change-spec

Adapted from GitHub's Spec Kit (MIT, `github/spec-kit` at `571736d3`), reduced to three moves that fit this repo. The spec is the source of intent for a task. Code is judged against it, never the other way round.

Upstream stops and waits for a human to approve the spec. We do not. The owner's standing instruction is to take decisions on his behalf when they are the best long-term choice, and to report each decision with its reason. So the spec records decisions instead of asking for them. The only things that stop the loop are money, his accounts or identity, and a change to a product rule he set himself.

## When it runs

1. **Before a plan issue opens.** No plan, no branch, no code until `docs/changes/<TASK-ID>.md` exists and passes ANALYZE.
2. **When scope moves.** A new requirement, a dropped one, or a discovery that changes the boundary: amend the spec first, then the code.
3. **Before reporting done.** CONVERGE, with evidence per requirement. That table is the backbone of the report.

One file per task ID, the same ID as the task list (`MIG-01`, `MIG-02`). Keep it in the tree. It outlives the conversation that wrote it.

The file at a glance:

```text
# MIG-01 <title>
Task: <task list entry>            Date: <date>      Ref: <branch or SHA>

## Context
## Acceptance scenarios
### P1 <story title>
1. Given ... When ... Then ...   (verify: tests/test_x.py::test_y)
## Functional requirements
- FR-001 MUST ...
## Boundaries
## Out of scope
## Assumptions
## Decisions
- 2026-12-31: <decision>. Reason: <reason>.
## Open questions
## Follow-up tasks          <- appended by CONVERGE only, never by the author
```

## 1. SPECIFY

Write `docs/changes/<TASK-ID>.md`. Sections in this order.

**Context.** Two to five lines: what is wrong or missing today, and who notices. Link the task list entry.

**Acceptance scenarios.** User stories with priority; P1 alone must be shippable. Each scenario is one Given/When/Then line:

- Given a shift is open and the drawer holds 40 EGP, When a cash sale of 10 EGP posts, Then the drawer reads 50 EGP and exactly one sale row exists.

The Then must be observable from outside the code: a row, a response body, a file, a screen, a log line. "Works correctly" is not a Then.

**Functional requirements.** Numbered `FR-001`, `FR-002`. Each starts with MUST or MUST NOT and names one capability. One requirement, one behaviour. If a sentence needs "and" to make sense, it is two requirements.

**Boundaries.** What the change touches: the files or packages you expect to edit, any migration, any API or wire-format change, any screen. Say explicitly when a database migration is involved.

**Out of scope.** The things a reader would reasonably expect this task to include and that it does not. This section prevents most scope creep, so write it honestly.

**Assumptions.** What you are taking as true without checking, and what breaks if it is false.

**Decisions.** Each decision taken under the owner's delegation: the decision, the reason, the date. Append only. A decision that later reverses gets a new entry naming the old one.

**Open questions.** Only what truly needs the owner: his money, his accounts, his identity, or a product rule he owns. Everything else gets decided, recorded under Decisions, and carried forward.

While specifying:

- No adjective you cannot measure. "Fast", "clean", "secure", "better", "small" are banned unless followed by a number and how it is measured.
- Every requirement must be checkable by a test, a query, or a named manual step. If it cannot be, it is a wish.
- Prefer fewer, sharper requirements. Ten that hold beat thirty that hedge.

## 2. ANALYZE

A read-only pass over the spec, yours or one handed to you. Read the file, change nothing, output findings. Four conditions, all mandatory.

1. **Every FR maps to a test.** For each `FR-###`, name the test or check that would fail if the requirement were unmet: a test file and name, or a named manual step. An FR with no owner is a finding.
2. **Every scenario names its verification.** Each Given/When/Then carries how it is verified, on the same line or directly under it. A scenario with no verification is a finding.
3. **No unmeasured adjective.** Scan for quality words and vague quantities. Each one is either replaced by a number or deleted. "Handle large carts" becomes "handle a 200-line cart with no visible pause".
4. **Files are counted.** List the files the change will touch, from Boundaries. More than about five is a finding: split the change into two tasks, or the spec into two specs. Five is a smell threshold, not a law; say why you kept six.

Output a short table: condition, requirement or line, finding, severity (blocker / required / nit). Then one verdict: ready to plan, or not. ANALYZE never edits the spec; the author edits it after reading the findings.

## 3. CONVERGE

Runs after the code exists and before the change is reported. Walk the spec against the tree, requirement by requirement, one evidence line each:

- `FR-003` met: `apps/api/app/routers/sales.py:118`, `tests/test_sales.py::test_cash_sale_posts_to_drawer` green on `abc1234`.
- `FR-007` not met: nothing writes `stocktake_line.adjusted_qty` outside the import path, and no test covers the reversal.

Evidence is a file and line, a command and its output, or a query and its rows. "Implemented" is not evidence. "The agent said so" is not evidence.

For every requirement that is not met, append a follow-up task under `## Follow-up tasks` at the bottom of the same file. One task per gap, naming the requirement it closes and the file it should touch. Append only.

**Never rewrite the spec to match the code.** If the code does something different and better, the spec was wrong: add an amendment showing the old requirement, the new one and the reason, and flag it in the report. If the code does something different and worse, that is a gap, not an amendment.

When everything is met, leave the file untouched and say so in one line. A clean converge with nothing appended is a valid and common result.

## Common failures

| Failure | What it looks like | Fix |
| --- | --- | --- |
| Spec written from the diff | Every FR matches a line already in the code | Rewrite the FRs from the task text, then converge again |
| The plan in disguise | Numbered phases and file lists under Boundaries | Move sequencing to the plan issue, keep intent here |
| Adjective as requirement | "Must be responsive", "must be robust" | Name the number and the way it is measured, or delete it |
| Scenario without a Then | Ends on "When the user saves" | State the observable result, or drop the scenario |
| Converge by trust | "FR-004 implemented" with no file or test | Reopen the artifact and produce the line |
| Silent amendment | An FR quietly reworded after the code was written | Old text, new text, reason, and a flag in the report |

## Reporting

The report carries the converge table, not a summary of it. Name the ref you converged against (commit SHA), list what is met with its evidence, list what is not with the appended tasks, and state what you did not check. "Done" without one converge line per requirement is a claim.

## Do not

- Do not write the spec after the code, then present it as if it came first.
- Do not let the spec grow into a plan. Sequencing and file layout belong to the plan issue.
- Do not open a plan issue on a spec that failed ANALYZE unless the finding and why it was accepted are recorded.
- Do not ask for approval to proceed. Decide, record, report.
