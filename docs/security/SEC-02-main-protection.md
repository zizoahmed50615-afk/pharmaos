# SEC-02 - what protects main, and what does not

Recorded 31 Dec 2026, 02:52 EET, by the writer. Evidence is the API's own responses, quoted.

## What is enforced now

Read back with `GET /repos/.../branches/main/protection` (**200**):

```json
{"force_pushes":false,"deletions":false,"pr_required":true,"approvals":0,"strict":true,
 "contexts":["Python lint ratchet (ruff 0.15.21)","Wheel · SBOM · OSV",
 "Migrations up/down/re-up · seed freshness · double apply",
 "JS — format / lint / typecheck / build / i18n / tests",
 "API gate verdict (a completed certificate names this commit)",
 "Lint and the database-free tests"],"enforce_admins":true}
```

So, on main, today: a pull request is required, six status checks are required and the branch must be
up to date before merging, force-push and deletion are blocked, and `enforce_admins` is true.

### The rules bite, proved twice, in both directions

With `enforce_admins` **false**, a direct push of an empty commit went through and the remote said so:

```
remote: Bypassed rule violations for refs/heads/main:
remote: - Changes must be made through a pull request.
remote: - 6 of 6 required status checks are expected.
   6379c2f..016d58a  HEAD -> main
```

That is the hole this issue exists for: a rule that reports a violation and then allows the push. That
push landed as `016d58a1a4e99141d40397b0e9ff5d04bda41baa` - an empty commit whose tree is unchanged
(`d52173c9849f6714eea1b6ba3c1d0de4cd006e13`, the same tree as `c3a1108` and `6379c2f`), kept
deliberately as the record of the test rather than rewritten away.

With `enforce_admins` **true**, the same attempt is refused:

```
remote: error: GH006: Protected branch update failed for refs/heads/main.
remote: - Changes must be made through a pull request.
remote: - 6 of 6 required status checks are expected.
 ! [remote rejected] HEAD -> main (protected branch hook declined)
error: failed to push some refs to 'https://github.com/zizoahmed50615-afk/pharmaos.git'
```

And the enforced path is usable rather than merely strict: a throwaway branch opened a pull request
(**201**, PR #2) and merging it before its checks had run was refused in the API's own words -
**405**, `"6 of 6 required status checks are expected."` The pull request merges once those checks
pass; it is gated, not blocked.

## The two concessions Gate 1 has to read

1. **The six required contexts are CI's jobs, not the four other workflows.** Design and quality,
   Queue check, Till gateway and Release record are not triggered by pull requests, so they cannot be
   required on one - requiring them would leave every pull request waiting for checks that never
   start. They still run on main after the merge. The API gate verdict **is** in the required set, so
   the certifying gate is enforced before the merge and the rest are post-merge. A pull request can
   therefore merge before those four have measured the merged tree.
2. **`enforce_admins` is true, so the owner identity cannot bypass either.** The escape hatch is not a
   quiet push: it is editing the ruleset, which is a deliberate act and appears in the audit log. The
   same token that pushes can edit the ruleset, which is the difference between a door with a key and
   a door with no lock.

## What is not enforced, and why

`POST /repos/.../pulls` with the push identity returned **`Resource not accessible by personal access
token`** until the token was given the Pull requests permission; with that permission the same call
returns **201**. The PR path therefore exists now, which is what makes the ruleset safe to enforce.

Our pushes are also gated by our own pre-push run of `tools/preflight/check-touched.sh` in the clone
that has the venv and node_modules. That remains a discipline rather than a control: nothing on the
server stops a push that skips it - except now the PR requirement does, for main.

## Appendix - BASE-02's close, recorded here at main's request

The same push (c3a1108) closed BASE-02, and the two records belong side by side because both are
about a rule that has to be shown to bite.

- Run: **52873697336** (Design and quality gates, sha `c3a1108b0c87e976d5f4868598b18c3d285125bd`),
  job **163691349758**, the register's quarter b, conclusion **success**.
- On `425dc1e` the same quarter read: `92 declared, 22 ran, 21 green, 0 failed, 1 not measured` and
  `check:register exit 78`.
- On `c3a1108` it reads: `92 declared, 22 ran, 22 green, 0 failed, 0 not measured` and
  `check:register exit 0`.

What makes that a close rather than a green is that exactly one row moved and nothing else did: the
row was inventory/lot-trace at 320 and 390, which the gate had refused to score because the panel had
no control and no declared action bar. The product fix (a visible close action in a declared bar) and
the declaration fix (a title that carries its lot number) turned a not-measured row into two passing
ones, and the run now prints both with their panel geometry, their action count and the number of
steps it took to reach them.
