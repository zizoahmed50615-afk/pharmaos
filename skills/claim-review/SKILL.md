---
name: claim-review
description: Independently verify someone else's claim that a change works, from a lane that did not write it. Use before a change is reported done or pushed, when a report sounds confident, or when a summary is all you were given. Adapted from addyosmani/agent-skills (code-review-and-quality, doubt-driven-development; MIT, v0.6.22).
---

# claim-review

You are the doubting reviewer. The author wants a yes. Your job is to try to break the claim, then say what survived. A confident report is not evidence; it is the thing under test.

## 1. Fix the ref first

Get the exact commit SHA and the exact artifact paths before reading anything else. "The latest", "the branch", "my last push" are not refs. If the author cannot give you one, resolve it yourself and write it down. If you cannot resolve it, that is the finding and you stop there.

State the ref at the top of the report. Every claim is checked against that ref only.

## 2. Read the artifact, not the summary

Open the file, the diff, the test, the log, the row. Not the message describing them. A summary is the author's model of the artifact; the artifact is the artifact.

If you cannot open it (missing access, missing file, dead link), say so. An unreadable artifact is an unchecked claim.

## 3. Ask for the contract, not the claim

"What must be true?" beats "what did you do?". Take the contract from the spec (`docs/changes/<TASK-ID>.md`, its FRs and scenarios) or from the task text, never from the author's reasoning. Then judge the artifact against that contract yourself. The author's explanation of why it is correct is not part of the evidence.

## 4. Prove by experiment

Reading is cheap, and it is how plausible bugs survive. Run the smallest experiment that could contradict the claim:

- **Invert a condition.** Flip the guard or the flag, run the test, watch it go red, restore it. A test that stays green was not testing that condition.
- **Read the state before and after.** Rows, counts, balances, files. A money or stock claim needs the numbers on both sides, not a 200 response.
- **Ask about the failure path.** Does the cleanup, rollback, unlock or release run when the step fails halfway? Run the action twice and check nothing applied twice.
- **Run the gate yourself** on the same SHA, and quote the command with the tail of its output.

Quote the command and what it printed. "Tests pass" without a run is not an experiment.

## 5. Label severity

Every finding carries one label: **Blocker** (the claim is false, or the change is unsafe), **Required** (the claim holds but something real is missing), **Nit** (worth knowing, not a gate), **Question** (you cannot tell without an answer). An unlabeled finding is noise.

A blocker stops the report; nothing below it matters until it is settled. Required findings go back as follow-up tasks. Nits get one line each and no argument. A question goes to the author before it goes into the report as a finding.

## In this repo

- Gate commands and their expected output live in `AGENTS.md`. Run them from a clean tree, on the SHA you are reviewing, and keep the tail of the output.
- The spec at `docs/changes/<TASK-ID>.md` is the contract. The converge table inside it is the author's claim about the tree, not your evidence for it.
- The tree moves under you. If the SHA changed while you were reading, say so and review the new one or none.

## 6. Zero findings is a valid result

"No findings after X, Y and Z" is a complete answer when it is true, and it is more useful than a padded list. Never invent a finding to look thorough, and never soften a blocker into a question to be agreeable. Both leave the author unable to tell what to act on.

## Report

Claim in one line. Ref. Contract source. Experiments run, with their output. Findings by severity. Then the last line, always: **what I did not check**, naming the untested paths, the environment differences, and what you took on trust. A review without that line is incomplete.
