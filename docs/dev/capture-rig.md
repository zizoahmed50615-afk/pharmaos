# The capture rig

Two things have to be true before a screenshot can be trusted: the page is served by the real route from
a clean build, and the database behind it holds the state the frame is supposed to show. `real-route.mjs`
owns the first. `capture-seed.sh` owns the second.

## `tools/dev/capture-seed.sh`

Establishes the whole capture state in one command: a licence activated on this device, an account that
can log in, a branch, a counter, and a closed shift with a cash supplier payment in it, so the printed Z
sheet has a real drawer on it.

It is **idempotent**. Every step either establishes its precondition or proves it already holds, prints
`OK <step>` or `FAILED <step>: <why>`, and the script exits non-zero naming the step it could not
establish. Run it twice and the second run says OK to everything and changes nothing. A shoot therefore
starts from a known state or stops with the reason, instead of starting from whatever a previous run left
in the database.

```bash
bash tools/dev/capture-seed.sh \
  --api http://127.0.0.1:8000 \
  --licence /tmp/device.license \
  --database-url postgresql://postgres@localhost:55432/pharmaos_qa_x
```

| step    | what it establishes                         | how                                                                    |
| ------- | ------------------------------------------- | ---------------------------------------------------------------------- |
| api     | something answers                           | `GET /api/v1/health`                                                   |
| licence | an active licence bound to this HWID        | `POST /api/v1/license/activate` when the status is not `active`        |
| users   | an account                                  | `python -m pharmaos_api.cli bootstrap-admin`                           |
| login   | a real session                              | `POST /api/v1/auth/login`, tokens written to `/tmp/capture-tokens.env` |
| branch  | a branch, found by name                     | `cli bootstrap-branch`, then selected by name (not by list position)   |
| counter | a named counter on that branch              | `POST /api/v1/tills`                                                   |
| shift   | a closed shift with a cash supplier payment | `cashier_service` open/close + `supplier_service.pay_supplier`         |

### It uses the product's own paths, not INSERTs

The first super_admin comes from `bootstrap-admin` and the first branch from `bootstrap-branch`, because
those are the paths a real install takes and a hand-written row would be a second, quieter definition of
what an account or a branch is. The shift goes through `cashier_service` and `supplier_service`, so the
drawer the sheet reports is a drawer the product computed, not a number the seeder typed.

### It does not start the API and does not decide the trust set

A sandbox that serves with the development keyring merged in does so through an entrypoint that lives
outside this tree. A capture script is not the place to decide what the trust set is, so the script is
pointed at a running API and leaves the keys alone.

### What it must never become

**A way for a test to pass.** If a product test ever depends on this script rather than on the product's
own path, the seeder has quietly become a fixture and the test measures the seeder. Its job is to prepare
a capture; nothing in the test suite may call it.

## Then shoot

```bash
node harness/real-route.mjs /cashier --widths 1440x3400:desktop --themes light --assert '<condition>'
```

Kill anything listening on the web port first: a stale `next start` serves the old build and the frame
comes back looking unchanged. Restart the API after an API change and log in again, because each process
mints its own JWT keys.

## Two defects the first version had, kept here as reasons

Both looked like facts and were coincidences, and both cost a run to find.

**A list position is not an identity.** The branch step took the first item in the branch list. That
looked idempotent and was not: a pytest run against the same database adds branches, the first item moves,
and the seeded counter is then looked for in the wrong branch. The script now finds the branch by name.

**A filter in the query string is not a filter.** The counter was selected with `?branch_id=`, which the
list route ignores - it answers with every counter the device knows. A counter from another branch passed
that read and then failed three steps later inside `open_session` with "Unknown till for this branch",
a failure far from its cause. The script now filters on the `branch_id` field of the row.

The seeder was proven against a database a test run had since polluted, not against a clean one. That is
the same standard as shooting rather than reasoning.
