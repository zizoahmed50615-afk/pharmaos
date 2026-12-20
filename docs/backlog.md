# Open backlog

Work that is deliberately not done, with the reason it is not done and what
"done" would mean. Anything here is a known gap, not a surprise later.

## An overstock ceiling that does something

Recorded 2026-12-18, owner's decision, post-launch. `branch_inventory.max_stock_level` stays as a
column, stays in the API, and the write path still refuses a ceiling below the effective trigger
(`E-STK-006`) - but the stock settings form no longer asks for it.

The owner's ruling, 2026-12-18: "once max >= the effective trigger is enforced, the ceiling and the
reorder point encode the same decision... There is no remaining case where the two numbers
disagree, so a second number is a second way to say one thing - and a pharmacist filling it in
learns that the product asks for something it does not use." In his words too: a cap that can
never bind "is not a fix, it is dead code with a comment on it".

What the field was reaching for is real, and it is a feature with its own design, copy and tests,
not a text box added during a launch:

- an overstock alert - warn when an order, or the shelf, would take the pharmacy above the ceiling;
- a cap on a manually entered order line, so "order 40" against a ceiling of 30 is questioned.

Either one gives the ceiling a job. Until one of them exists, nothing reads the column: the
suggestion is `trigger - on_hand`, and a stored ceiling that a later trigger raise leaves behind is
left untouched rather than silently rewritten.

That residual is the rule the next feature inherits, not a clean column. Because the form no longer
offers the field, a stored ceiling below the effective trigger can exist (the catalogue import and
API clients can still write one). Whoever builds the overstock feature must either ignore a ceiling
that sits below the trigger, or reconcile it on read and say so - it must not assume the pair is
coherent, because the write path only checks a pair the caller actually sends.

Done means: one of the two designs above is chosen, written, tested, and the ceiling is asked for
on the screen that uses it.

## SBOM does not cover `apps/mobile`

Recorded 2026-12-12 (F-07a). `apps/mobile` is not a pnpm workspace member and
has no lockfile in the tree, so its dependencies cannot be resolved from
anything committed here. The generator names it in the SBOM itself
(`metadata.properties` -> `pharmaos:not-covered`) so nobody reads the document
as covering the mobile app.

Deliberately out of scope: the mobile app is not in the release. If it ever is,
it needs its own lockfile committed, and the generator's coverage check will
then fail until the SBOM includes it. That is the intended behaviour, not a bug
to work around.

## A branch with more than one till must ask which counter

Recorded 2026-12-12, owner's decision. `cash_sessions.till_id` stays nullable.
Before a branch runs more than one registered till, opening a drawer on that
branch must require choosing the counter — no silent default. Reason and the
owner's wording are in `DECISIONS.md` ("Drawer counter (`cash_sessions.till_id`)
stays nullable — with a precondition").

## Audit-log archival and rotation

Recorded 2026-12-12, deferred on purpose. The ledger is append-only and grows
forever: on a pharmacy device that runs for years it becomes the largest table in
the database, and there is no rotation, no signed export and no archive path.

Deferred because archiving touches the evidence. Any scheme that moves rows out
of `audit_logs` has to keep the hash chain verifiable across the boundary and
keep the anchors meaningful, and a wrong design quietly weakens every audit
claim the product makes. The alerts on top of the ledger (F-12) were the more
valuable next step: a log nobody reads is not a control.

Done means: a documented, signed archive file per period, a verification path
that still proves the chain across archived and live rows, and a retention policy
the owner chooses — not one we pick for them.

## Every function a migration creates must resolve its dependencies under a pinned search_path

Found on 2026-12-16, while chasing a red chunk in the API gate. One case is already
fixed at the source: `public.arabic_search_fold` is called schema-qualified inside
`pharmaos_search_key`, because unqualified under a pinned `search_path` the restore
fails with "function does not exist" — and both `pg_restore` and an index build run
with `search_path` pinned. That fix was measured on the backup round-trip.

What has NOT been done: an audit of every function every migration creates. The
three migrations that mention `arabic_search_fold` and the trigger functions were
checked; the rest were not. A single unqualified call in a restore path is rarely
the only one, and the failure surfaces at the worst possible moment — the night a
pharmacy needs its backup — so this is worth a proper pass rather than a footnote.

Done means: a list of every function created by the migrations, each one's
dependency resolution checked under `SET search_path = ''`, and the drill proved
against a freshly migrated cluster rather than against the QA database.

## Record one real Invalid verdict and replay it

The Invalid and re-issue paths are proved against a hand-written stub of the port, because ETA
sandbox access does not exist yet. That is the weakest link in the e-receipt tests: a stub can only
prove that the code does what we believed the authority does.

Done means: one real Get Receipt Details response with an Invalid verdict, captured once from
PreProd and replayed as a fixture, so the per-field reasons in the test are the authority's actual
reasons rather than ours. Then the re-issue test proves the shape ETA returns, not the shape we
assumed.
