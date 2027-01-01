---
name: pharmaos-fastapi-security
description: >-
  Use when touching a FastAPI router, a dependency, auth, permissions, an upload or logging. Holds the
  branch-isolation guard, IDOR and mass-assignment checks, the JWT algorithm pin, safe client errors,
  capped uploads and log hygiene to the modules in this tree that already implement them.
---

# FastAPI security

Every route is a door. The guard is in `apps/api/src/pharmaos_api/branch_access.py`; a route that is not
behind it is a route that trusts the caller.

> **THE RULE THIS FILE IS UNDER, the same one in all six `pharmaos-*` skills.** A fix that would change
> commercial behaviour - pricing, tax, stock, permissions, licensing - stops immediately and comes back
> as a decision the owner has to make. The agent fixes quality and security. It does not invent business
> rules, and "who may do this" is a business rule.

## Use when

- A change touches `apps/api/src/pharmaos_api/routers/`, `deps.py`, `security/`, `uploads.py`, a service
  that a route reaches with an id from the request, or anything that writes a log line or an error body.
- Not for licensing and device binding (`pharmaos-windows-licensing-printer` covers those when it lands)
  and not for the money rules themselves (`skills/pharmaos-money-pos-invariants/SKILL.md`).

## Checklist

- [ ] **Branch isolation.** Any route that takes a `branch_id`, or an entity id whose row carries a
      branch, is covered by `branch_scope_guard`. The module's own rule: another branch's explicit
      `branch_id` is 403 `PERMISSION_DENIED`; another branch's entity id is 404, so ids are not confirmed
      to exist. A new route is a new row for `apps/api/tests/test_branch_isolation.py`, which fails when
      a route taking a branch or an entity id is not covered. Run it.
- [ ] **IDOR.** Every id that arrives in a path, query, body or form is resolved and ownership-checked
      before it is used. The patterns are `ENTITY_PATH_PARAMS` and `ENTITY_BODY_KEYS` in that module;
      a new entity id that is neither is a hole the test cannot see.
- [ ] **No mass assignment.** One request model per operation, and fields the client may not set
      (`branch_id`, totals, permissions, licence state, `business_day`) never come from the body. No
      `setattr` loop and no `**payload` into an ORM object.
- [ ] **JWT.** Decode with `algorithms=[settings.jwt_algorithm]`, as `security/jwt.py` does. The
      algorithm is never read from the token, and `alg=none` is never accepted.
- [ ] **Client-safe errors.** Raise `ApiError` with a stable code from `errors.py`. `details` carries no
      stack trace, no SQL, no filesystem path and no secret. The code registry is append-only.
- [ ] **Log hygiene.** No password, token, cookie, national id, insurance number or full request body in
      a log line or an exception message. `services/support_diagnostics.py` is the model for reading
      logs back without leaking them.
- [ ] **Uploads.** Read through `uploads.read_capped(request, file, max_bytes)`: it rejects an oversize
      `Content-Length` and stops streaming at the cap. Validate the extension and the content, and never
      join a client-supplied name into a path (basename plus an allow-list, never a `..`).
- [ ] **Permissions.** Permission strings come from the source, not from a second list: `check:permissions-source`,
      `check:perm-coverage` and `check:route-coverage` are the gates, and they run in `pnpm run check:all`.

## Limits

- No new auth scheme, no second way to authenticate, no "temporary" bypass flag.
- No loosening a permission or widening a branch scope to make a test pass. Who may do what is a
  business rule: stop and report it.
- No disabling a security rule in `pyproject.toml` (the ruff `S` rules are the bandit findings; each
  existing per-file ignore has a written reason beside it, and a new one needs one too).
- No test that asserts a 403 by catching the exception type alone. The status and the error code are the
  contract.

## The report

Which route, which guard, which test. A security change with no test that fails without it is a change
nobody can review: the test is the evidence, and `apps/api/tests/test_branch_isolation.py` is where the
branch-isolation evidence already lives.

## What this file does not own

`skills/pharmaos-testing-static-analysis/SKILL.md` owns how the test is written and how the static tools
are run. `skills/pharmaos-audit-remediation/SKILL.md` owns the ledger a security finding is closed in.
