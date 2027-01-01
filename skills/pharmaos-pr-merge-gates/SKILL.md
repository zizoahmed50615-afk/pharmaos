---
name: pharmaos-pr-merge-gates
description: >-
  Use when creating a branch, committing, opening a pull request or merging into main. Branch from
  current main, keep commits atomic, bring the branch up to date and re-verify on the final head, merge
  only when every required check is green on that head, then watch main at the merge sha.
---

# PR and merge gates

A merge is a claim that this sha was measured. The only sha that counts is the last one.

> **THE RULE THIS FILE IS UNDER, the same one in all six `pharmaos-*` skills.** A fix that would change
> commercial behaviour - pricing, tax, stock, permissions, licensing - stops immediately and comes back
> as a decision the owner has to make. The agent fixes quality and security. It does not invent business
> rules, and a green branch that quietly changed one is worse than a red one.

## Use when

- You are about to create a branch, commit, push, open a PR or merge.
- Not for deciding the order of several open PRs that touch the same files: that is
  `skills/merge-containment/SKILL.md`, and it is a measurement, not a preference.

## The branch

- **From current main.** `git fetch origin && git switch -c <name> origin/main`. Not from a feature
  branch, and not from the base a task description happens to name: the base moves.
- A task description that names a branch was written when that branch was open. One such description
  named `fix/toast-band-class`; that branch merged as `da4ebfb` through PR #42 and no longer exists as a
  base. The rule is general on purpose: **branch from current main**.
- The name says the change (`fix/audit-remediation`, `fix/api-gate-fresh-states`). One concern per branch.

## The commits

- Small and atomic. Each one compiles, and its message says what was wrong, what the fix is, and the
  evidence: the commands, the outputs, the ids.
- Never hand-edit a generated file. Run the generator in the same commit as the change that moved it
  (`apps/web/scripts/register-header.mjs --write` and its siblings).
- Never cherry-pick another lane's commit. Replay with `git rebase --onto` so its commit stays its own,
  and never rewrite its message.

## Before the merge

1. **Bring the branch up to date with main.** Main is protected with `strict: true`
   (`docs/security/SEC-02-main-protection.md`), so the branch has to be current before the merge.
2. **Re-verify on the head that will merge, not on the head that was green.** Taking main in rewrites
   the head. For a head that touches `apps/api/**` that voids the API certificate, because the
   certificate names a sha, and `check:api-gate-fresh` fails when the certified sha is not `HEAD`. The
   re-sweep is the cost of the update, and it is paid before the merge rather than discovered after it.
3. **Every required check green on that head.** The six contexts are named in
   `docs/security/SEC-02-main-protection.md`: Python lint ratchet, Wheel / SBOM / OSV, Migrations
   up/down/re-up, JS format/lint/typecheck/build/i18n/tests, API gate verdict, and the database-free
   tests. Design and quality, Queue check, Till gateway and Release record do not run on a pull
   request; they run on main after the merge, which is why the next section exists.

## Forbidden

- Force-merge, admin bypass, or merging on pending or red checks. `enforce_admins` is true, so the
  escape hatch is editing the ruleset, which is a deliberate act and appears in the audit log.
- `--no-verify` on any gate. A hook that is in the way is a measurement, not an obstacle.
- Pushing to the legacy repository (`pharmaos-platform`), and committing to `main` except as a
  fast-forward onto a proven tip.
- Merging a subset of a PR queue after its superset (`skills/merge-containment/SKILL.md`).

## After the merge

- Watch the checks on `main` at the merge sha, including the four workflows a pull request never
  triggers. A green on the branch is not a green on main.
- A failure is reported immediately, with the job name, the sha and the first red line, and it is not
  repaired by moving the merge.

## Checklist

- [ ] Branch cut from `origin/main` at a sha I wrote down.
- [ ] Commits atomic, messages carrying evidence.
- [ ] Branch up to date with main.
- [ ] Every required context green on the final head, quoted.
- [ ] A fresh API certificate naming that head, if the head touches `apps/api/**`.
- [ ] Nothing merged on pending or red, nothing bypassed.
- [ ] Main watched at the merge sha, result reported.

## What this file does not own

`merge-containment` orders a queue of PRs. `gate-red-diagnosis` localizes a red chunk.
`instrument-audit` decides whether a green may be trusted. `skills/pharmaos-audit-remediation/SKILL.md`
owns the work that happens between the branch and this file.
