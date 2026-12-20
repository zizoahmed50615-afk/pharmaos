# The audit chain's position, and the lock it holds

Written 17 Dec 2026, after the transaction-boundary change made a latent deadlock
into a reproducible one. This is the design note that has to exist before the
migration does.

## What happens today

`audit_chain_append()` (20261212000500) is a BEFORE INSERT trigger. It takes
`pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'))`, reads
`MAX(chain_seq) + 1` and the previous row's hash, and writes `chain_seq`,
`prev_hash` and `row_hash` onto the new row.

A transaction-scoped lock is held until the transaction ends. Since a request now
holds one transaction for its whole life, the lock is held from the request's first
audit row until it commits — not for the microseconds the append takes.

`audit_service.record_independent` opens a SECOND connection so a failure row
survives the failure it records. A lock belongs to a connection, so that write
cannot inherit the request's lock: it waits for a lock the request will only release
when it finishes, and the request is waiting for that write. Deadlock with no
timeout. `tests/test_audit_chain_lock.py` reproduces it in 3.8 seconds.

Eight tests fail on it today: `test_admin_totp.py` (4), `test_auth_audit.py` (2),
`test_auth_flow.py` (1), `test_mobile_auth.py` (1). Every one is a failed-login path:
a request writes an audit row and then calls the independent writer. In production
that is a till freezing while a pharmacist mistypes a password.

`SET LOCAL lock_timeout = '3s'` in `record_independent` turns the hang into a loud
error. That is a net, not a fix, and it should stay after the fix.

## The constraint any fix has to respect

Dense positions: a rolled-back transaction must not leave a hole, because
`audit_chain_verify()` reports a hole as `gap: expected position N` — indistinguishable
from a deleted row, on a ledger that is evidence.

Two concurrent commits must not take the same position, and the second must see the
first. Today the advisory lock does both. Whatever replaces it must still do both.

## What reads a position inside the transaction

This is the part that decides the shape of the fix, and it is why this is not a
one-line trigger swap:

1. `audit_chain_anchor(...)` seals the current head. `cashier_service.py:550` calls it
   for the Z-report seal, inside the same request that has just written audit rows.
   If positions are assigned at commit, the seal covers the chain WITHOUT this
   request's rows, and those rows are numbered after the anchor — so the anchor no
   longer describes "the chain up to here".
2. `audit_service.py:258` does the same for the boot seal.
3. `audit_chain_verify()` walks `ORDER BY chain_seq`; rows with a NULL position would
   sort last. Correct after commit, wrong inside the transaction that wrote them.
4. Anything that reads `row_hash` back after inserting a row would see NULL.

## Option A — assign the position in a deferred constraint trigger

`AFTER INSERT ... DEFERRABLE INITIALLY DEFERRED`, taking the same advisory lock, but
now only for the commit. No transaction holds the lock across its own work, so the
deadlock disappears and density survives: the lock serialises the two commits, and
the second one sees the first one's committed row.

Three things make it bigger than it looks:

- The row must be inserted with `chain_seq`/`prev_hash`/`row_hash` NULL, so all three
  columns lose NOT NULL. A unique index tolerates many NULLs, so the uniqueness
  guarantee survives; a placeholder value would not (two uncommitted rows would
  collide on it).
- `trg_audit_immutable` (20260711000600) raises on any UPDATE of `audit_logs`, so the
  deferred trigger cannot write the position back. The guard needs exactly one
  exception: an UPDATE that sets only those three columns, only while a
  transaction-local flag the chain function itself sets is on. Any other update keeps
  raising, and the exception has to be narrow enough to be checkable in a test.
- The hash is computed over the position, so the hash has to be computed at commit
  too — never at insert — or the chain verifies against a position that did not exist
  when the row was hashed.

And the anchor problem above is unresolved by Option A: the Z-report seal would have
to force a flush of the deferred queue first (`SET CONSTRAINTS ALL IMMEDIATE`) so the
rows it has written carry positions before it seals. That is one line, but it has to
be found, not assumed.

## Option B — no lock: MAX+1 under the unique index, retried

Drop the advisory lock. The trigger assigns `MAX(chain_seq) + 1`; two concurrent
inserts collide on `uq_audit_logs_chain_seq`, and the loser retries. Density survives
(a rollback's number is simply reused), and nothing is held across a transaction.

The cost is that the retry lives where the INSERT happens, which is the caller's
flush — often the request boundary, not the service. Catching a unique violation
there and retrying means the boundary has to know which index it hit, and the audit
row is one of many in that flush. That is a worse place for this logic than a trigger.

## Recommendation

Option A, with the anchor flush (`SET CONSTRAINTS ALL IMMEDIATE`) as part of it, and
the guard exception written as a test: "an update that changes anything but the three
chain columns still raises". Option B is only attractive if the deferred trigger's
anchor interaction turns out to be unworkable.

Either way the proof is the same and it already exists: `audit_chain_verify()` over a
table written through both paths, the anchor tests, and
`tests/test_audit_chain_lock.py` passing instead of failing. The lock_timeout stays.
