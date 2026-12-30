# Known fragilities

Things worth knowing that nobody would guess from the outside. History rather
than open risk, where that is what they are.

## The shell's recede was an exact pathname match, and is being removed

Until today the sale screen showed a reduced shell: one labelled menu instead of
the row of eleven, and three rail destinations instead of twelve. The condition
was `pathname === '/pos'`, exact string equality on next/navigation's
`usePathname()`, in two components independently:
`apps/web/src/components/topbar.tsx:90` (`collapsedNav`) and
`apps/web/src/components/icon-rail.tsx:58` (`tillOnly`).

It held only because the route is `/pos` and the app sets no `basePath` and no
`trailingSlash`. A trailing slash, a locale prefix or a nested route under the
sale screen would have stopped the recede in both components at once, without
failing anything - the screen keeps working, it just shows the full shell.

Two things came out of that, and the second is why this is written down:

- A frame of the sale screen looked exactly like a reverted shell, because the
  capture harness sets the router path only when it is told to, so a POS frame
  shot without that flag renders the POS content inside the home screen's shell.
  Same commit, same page, two different pictures.
- The owner has since asked for the full shell on every screen. The recede is
  being removed rather than made forgiving, so the exact match is going rather
  than becoming a segment match. What stays is the null guard that came with it,
  which was a fix: the rail tests `allItems.length` rather than `items.length`,
  so a filtered rail still renders.

If a reduced shell is ever wanted again, the comparison needs to match the first
path segment and nothing looser: `startsWith('/pos')` would also match
`/pos-anything`, and `icon-rail.test.tsx` asserts that `/pos-anything` must not
match.

## The inventory cache can be wrong for up to fifteen minutes, and that is a bound

`branch_inventory.cached_quantity` is derived from the batch rows: every product
writer recomputes it, and `inventory_service.heal_cache_drift` rebuilds it wherever
the two disagree - at boot, and every 15 minutes from `_inventory_cache_periodic_task`
in `main.py`. Nothing else writes stock into that column.

**The worst case, stated as a number rather than as a reassurance**: a drift that
arrives between two passes - a support fix in SQL, a partial restore, a hand-run
script - stays on the cache for **up to one cadence**. The cadence is
`inventory_cache_sweep_seconds`, default **900 s (fifteen minutes)** and floored at 60 s
in the task, so the bound is whatever the operator set and fifteen minutes unless
somebody changed it. During that
window the inventory list's quantity, its low-stock filter, its sort order and the
shortage trigger all read the cached column, so a pharmacist looking for what to
reorder is looking at a list that can be wrong in both directions: an item that looks
stocked and is not, or a shortage that does not exist.

What that window does **not** reach:

- **The till.** `/pos/stock` and the sell gate both read the batch rows, so the
  counter always knows the figure it can dispense from, and the oversell confirmation
  names it. A client that submits without that confirmation gets `E-STK-008` with both
  figures rather than `E-STK-001` "insufficient stock".
- **The record.** A rebuild only copies batch truth, so a repair cannot write a number
  the batch rows do not hold, and it cannot accumulate. The heal re-checks after
  rebuilding and rebuilds once more if anything is still drifted; `residual` in the
  cadence log is what survives both passes, so it stays 0 for a single stray write and
  only goes non-zero when something rewrites the column faster than the pass repairs
  it. That repetition is the signal, not a metric that converges silently.

What it does not reach at all: **a shortage row opened from a figure that turned out
to be wrong stays open.** Rows are opened from the cached figure by
`shortage_service.sync_auto` and closed by a receive (`close_on_receive`), and the
lifecycle - open, ordered, received, unavailable, cancelled - has no honest status for
"the record was wrong". The heal names those rows and logs them and leaves the state
machine alone, because inventing a status is a decision for the product owner.

## Roles: refuse a stale permission write (open, named 2026-12-19)

Two people editing one role's grants from two screens: the second save silently overwrites the first,
and neither reader is told. The shape is a revision the client sends back with the grants and a 409 the
screen turns into «اتغيرت من حد تاني، حدّث الصفحة».

It belongs with the grant table (`20261219000500_user_permission_grants.sql`), not with the roles screen:
a stale write is a fact about the rows, and a screen that has to reconstruct it from what it last read is
a screen that will get it wrong under a slow link.

Order: after `entry.tsx` and after the three screens he named (setup, about, operational health). The one
item from the scorer's list on that screen still open.

## Inventory batch code: proven on real rows (2026-12-19)

The lateral join behind `batch_code` was merged "unproven at the query" and is now measured on a rebuilt QA
database (159 migrations) over planted rows, three cases:

- **two active batches, `INS-FIRST-2027` inserted first and `SOONEST-2026` second -> `SOONEST-2026`.** The
  case a `MIN(id)` or a "most recent" rule gets wrong while looking plausible.
- **one active batch with `quantity 3, held_quantity 3` - everything held -> null**, so the cell says
  «بدون كود تشغيلة» rather than naming a batch the till cannot sell from.
- **one `is_deleted = true` batch -> null.** A deleted lot is not a batch code for a row.

Still owed: a permanent test, which is the next run's work. The measurement is a fact about today's rows,
not a guard.

## A frame can assert a state its build did not have

`render.mjs` builds from source, and a run started immediately after an edit wrote a picture of the
_previous_ build: the image was of the code before the fix while the report said after. An image is the
evidence of last resort, so a stale one is the most believable kind of wrong - the setup lane charged a
disabled second control from a frame like this and had to withdraw it, and the control was white-filled,
dark-texted and `disabled: false` on a fresh build.

`check-bundle-fresh` exists for this. The rule is that it is a **precondition before a frame is named in a
report**, not a check someone remembers to run.

Ask of every pack: **does the frame's build id match the head the report names?** The about lane's PNGs
carry commit and build id in `tEXt`, the stores lane's name the commit, the parked lane's name commit,
port and pid. A pack that does not say which build it is of cannot be cited as evidence about a commit -
that is a fact about the pack, not a formality, and the one pack without it is the one that produced the
bad frame.

## `REAL_SERVER_PID` was a provenance field that could only be null

`harness/check-real-route.mjs` writes `commit`, `port` and `serverPid` into every frame's JSON line,
and the three exist to disagree with each other: a stale server answering on the port, a tree
transplanted out of a commit, a write silently refused for a missing cookie. But the script spawns
`next start` itself, so the caller could never know the pid, and every frame carried
`serverPid: null` beside a commit and a port. Provenance that looks complete and is not is worse than
none: it reads as checked. Fixed at the source — the field now defaults to the child the script
started, and a caller that did start the server outside can still override it.

The general shape: **a provenance field a caller cannot possibly fill is a constant wearing a
measurement's clothes.** If the instrument knows the value, the instrument should write it.

## A `next build` while a stray `next start` holds `.next` produces a shell that never leaves «جارٍ التحميل…»

Measured on 19 Dec 2026 while shooting the parked-sales screen: after a `next build` that ran while a
second `next start` (from an earlier capture) was still serving out of the same `.next`, every
authenticated route rendered the app's boot spinner and nothing else — `/pos`, `/catalog`, any route
inside the shell — while `/login` rendered normally, `document.body.innerText` was exactly
«جارٍ التحميل…», `localStorage` was empty (the client never hydrated), and the API answered every
request in about 10 ms through the app's own proxy. `rm -rf .next` and a clean rebuild fixed it.

**It looks exactly like a product defect**: a shell that hangs on every screen but the login page.
Two independent rebuilds from a clean `.next` produced working frames from the same source, which is
what separates a stale artifact from a broken product. If a lane sees this, kill every `next start`
and `next-server` first, then rebuild before filing anything.

## A cleanup that removes a directory somebody else's symlink points at

`/tmp/gd/node_modules` and two `packages/*/node_modules` were symlinks into a scratch worktree. Deleting that
worktree as disk cleanup left the symlinks dangling, and `tsc` then reported **9,575 errors** on a tree that
was fine - missing `@tanstack/react-query`, missing `next/types`, `React` namespace gone. `pnpm install
--frozen-lockfile` restored it from the local store in 4.9 seconds and the same tree typechecked clean.

The reason it is worth writing down is not the fix. It is that the next person sees 9,575 errors and concludes
the product is broken, or worse, starts fixing them. This is the same family as a name that claims provenance:
a path that used to point at something real and now points at nothing, with no record that it changed.

Check `ls -la` before deleting a directory that anything else may reference, and treat a typecheck that goes
from 0 to thousands of errors in one step as an environment fact until proven otherwise.

## A fresh checkout needs its own `node_modules`, and a symlinked one fails as a missing dependency

**A lane that rebases into a fresh tree and symlinks `node_modules` from its existing checkout gets
`next build` refusing with a Turbopack root-directory error** - a message that reads like a missing
dependency or a broken workspace, and sends the reader into `pnpm install` and the lockfile for an
hour. The build is fine; the tree is fine; the link is the problem.

Hardlinks work: `cp -al <existing>/node_modules <fresh>/node_modules`, and the same for every workspace
package (`apps/web/node_modules`, `packages/ui/node_modules`, ...). A hardlink is a real directory entry
with the same inodes, so Turbopack's root detection sees a directory where a symlink gave it a path that
resolves outside the project.

The general form is the one this file keeps recording: a failure that names a missing dependency when the
dependency is present is a fact about the environment, not about the code. Read the error as "this tool
cannot see the tree the way I assumed", and check how the tree was made before changing anything in it.

## An assertion that names a literal the product also owns

An assertion that names a literal the product also owns disagrees with the product exactly when the product
improves. Three instances in one night, three layers down:

- a harness state pinned the old words of a redundant-grant label, so it failed precisely when the label
  became true and the only way back to green was to revert the improvement (roles, `R1manager`);
- a pack's `name` field was `aria-label || textContent || placeholder`, a chain that always answers, so a
  control with no accessible name and a control with a good one wrote the same field and no assertion on it
  could be red;
- a width test pinned a panel's class string character for character and went red when the arbitrary value was
  rewritten with underscores for Tailwind's parser - a test that fails on a rename teaches people to update the
  test instead of reading it.

The rule that covers all three: a state asserts structure and semantics, the scorer asserts copy, and an
assertion that has to name something the product owns names it by asking the product at run time. Where a
literal cannot be avoided, the assertion names the rung that answered (`nameSource`) or the shape rather than
the spelling (`max-w-[min(20rem,` and a reference to `--page-margin`).

The instruments built from this: `check:state-copy-literals` (a state that pins a dictionary sentence is a
finding, ratcheted at the 245 that already exist), the pack `name`/`nameSource` field, and
`check:dynamic-keys` (a key that no author can see fail, in three source shapes and two text shapes).

**AND THE SAME SHAPE, MEASURED AGAIN ON 30 DECEMBER 2026, WITH THE DURABLE FIX NAMED.** 83218d3 (16:00)
bound the POS alternatives where they are read - `const alternatives = altQuery.data ?? null` - and the
sheet printed `{alternatives.note}` instead of `altQuery.data.note`. The note had not moved: same
`shrink-0` paragraph, same place outside the scrolling list. `pos-alternatives-structure.test.ts` greps
the SOURCE for the old literal, so it went red about a note that was exactly where it should be, and the
first JS verdict in five hours carried it. The rename in that test is a repair, not a fix: the next
rename breaks it the same way. **The durable fix is to assert the RENDERED structure** - the note is a
sibling of the list and outside the scroller, which is a fact about the DOM the harness can see and not
about a string in a source file. A structure test that greps source can only ever be as stable as the
identifiers in it. Recorded as a row for after launch, not for tonight.

**A FAILURE THAT REPEATS IDENTICALLY UNDER THREE TIMEZONES IS NOT A CLOCK.** The three-timezone run
exists to catch time-dependent tests, and it earned its keep the other way round here: the same
assertion failed under UTC, Africa/Cairo and Pacific/Kiritimati with the same line, which says at once
that time is irrelevant and the defect is static. Worth remembering when reading a red - identical
across timezones means the diagnosis does not need to think about time at all.

## The population is narrower than the name (open, named 2026-12-20)

Four measurements on the night of 2026-12-20 had the same shape: a count whose name claimed more than its
population contained.

- `targets_under44` swept a display `receipt` is not on, so a screen with no controls on that display read as
  a screen with no small controls;
- a `POPULATION` entry in `scripts/gate.mjs` named a gate that does not exist, so the gate list certified a
  subject nobody ran;
- `check:manifest` certified a harness file by reading its bytes, so a missing comma in `gate.mjs` left the
  runner unparseable for three commits while the manifest called it present;
- `check:dynamic-keys` matched whole sentences but not their fragments, so a key could ship in a piece the
  gate never read.

**The widest one is the sweep itself.** On `2ea974f3` the harness has 35 pages and 20 of them declare at least
one state: `license, users, devices, alerts, catalog, opening, zreport, exchange, receivables, customers,
receipt, card` and the design instrument's own `design`, `designGrid`, `designStage` declare none. A page with
no declared state cannot be shot, cannot be scored and cannot be proven - so a sweep that counts screens
without counting addressable screens reads better than it is. `check:state-pages` now records the count
(15 at `2ea974f3`, `state-pages.ratchet.json`) and it may only fall: a new page with no state exits 1, and a
page that gains one must lower the record in the same commit or the run exits 3 STALE.

The rule: **a number is only as wide as the set it was counted over, and the set has to be named in the same
breath.** Where a count is published, publish the population beside it.

## A redaction pattern is a measurement, and its population must cover every format it claims to (2026-12-20)

The lane-level scrubber in use was `sed 's/ghp_[A-Za-z0-9]*/[REDACTED]/'`. That covers the classic GitHub
token prefix and not the fine-grained one, which starts `github_pat_` - so every lane's log scrubber covered
the format being retired and not the format being adopted, while being described as "scrubs tokens". Same
defect as a gate that prints six of twenty and reads as a result, and the same section of this register: the
population is narrower than the name.

The pattern that covers what the name claims:

```
sed -E 's/(ghp_|gho_|ghu_|ghs_|ghr_|github_pat_)[A-Za-z0-9_]+/[REDACTED]/g; s/AKIA[0-9A-Z]{12,}/[REDACTED]/g'
```

Two rules follow from it:

- **A redaction pattern is written with its population stated**, in the same place it is used: "redacts GitHub
  classic, fine-grained and OAuth prefixes, and AWS access key ids" - so the next person adding a format knows
  where to add it, and a reader can tell what it does not cover.
- **A scrubber is tested with a token of every format it claims**, not one. A pattern proved on the format
  being retired is a pattern proved on the wrong sample.

This entry exists because the scrubber was the only thing standing between a credential and a durable archive,
and it was matching one prefix out of six.

## A print-only page must be captured under print media, or the capture measures its absence (2026-12-20)

Three surfaces have now been in this trap: `receipt`, `rxprint` and `zreport`. Each is `display:none` on screen
and exists only under print emulation, so a capture that does not emulate print photographs a page that is not
there - and the frame is the shell's empty area, which reads as "this screen has no controls" rather than "this
screen was not measured".

It is a class, not three incidents. `render.mjs` calls `emulateForPage` before the load for exactly this
reason, and the page list names print-only pages so a sweep does not count them as swept. The rule for a lane:
**if the subject is on paper, the capture emulates print before navigation, and the pack says which pages were
measured that way** - otherwise the frame is evidence of nothing and the reader has no way to tell.

## A fixture must answer the shape the screen declares, because a wrong key does not fail loudly (2026-12-20)

The audit grid test mocked the route's list as `entries`; the route sends `rows`, and the page reads
`pages.flatMap((p) => p.rows)`. A wrong key did not produce an empty page - `flatMap` over a callback returning
`undefined` appends the `undefined` as an element - so it produced one phantom row and the render died inside
the row on the first property read, at `page.tsx:727`, twenty lines and one file away from the mistake.

So a test that fails inside a component is a fixture question first: **check the shape before reading the
component.** A crash that names a property of an object nobody meant to create is a shape mismatch upstream, not
a missing guard downstream - and adding `?.` to the component would have made the phantom row render as a blank
line and the test pass over nothing.

The corrected fixture carries the route's own page (`rows`, `window`, `total`, `next_cursor`, `summary`) and a
complete `AuditIntegrity` (`chain`, `anchors`, `anchor_log`, `gap`), and it pins both branches of the row: one
written before the chain (`chain_seq: null`) and one the chain walk names (`chain_seq: 42`).

## A conflict resolution is a change, and "take my whole file" discards work silently (2026-12-20)

The catalogue lane rebased onto a tip that already contained the same provenance deletion it had made itself.
The conflict landed on `trust/page.tsx`, and the resolution took its own whole file - which dropped 26 lines
the tip carried and the branch did not: a coverage-axes block and its gap-filter buttons. The merge would have
succeeded. That is what makes this the hardest class of loss to find afterwards: no gate fails, no test goes
red, the branch's own frames still match the branch.

**The rule: when a rebase or merge conflicts on a file both sides edited, the resolution is a merge of the
hunks, never a side. If the hunks cannot be merged in the time available, stop and say so** - a held branch
costs a pass, a silent revert costs the work. `git checkout --ours/--theirs` on a whole file is only correct when
one side's changes are wholly superseded, and that is a claim to state in the commit rather than a reflex.

The lane caught it itself before landing, which is the outcome the rule is for: the resolution is only as safe
as the person's willingness to look at what the other side had.

## A page with no scroller makes "nothing hides content" vacuously true (2026-12-20)

`check-x-scroll` on the catalogue reports 0 scrollers at 320, 390 and 768 and then **refuses to pass**: "NOT
RUN, no horizontal scroller was measured on any page at any width, so 'nothing hides content' would mean
nothing". That refusal is the right shape for every gate whose subject is a count of defects: zero findings over
a population of zero is not a clean result, it is a measurement that did not happen. The distinction the gate
draws - `0 hiding` over N measured scrollers versus no scroller at all - is the one every `0 of N` in this
register should be able to make.

## A replay is proved by the change, not by the tree (2026-12-20)

When the working repo became a single parentless commit, every lane branch had to be replayed onto it instead of
merged - a merge would drag the old history back in, which is the thing the new repo exists to be free of.

**A throwaway merge is not the oracle here.** With no shared ancestry git has no merge base, so
`merge --allow-unrelated-histories` reports every differing file as add/add - 29 conflicts on a four-file branch -
and the result says nothing about whether the replay kept the work.

**What proves a replay is a pair of statements about the change:**

1. `git diff <branch> <replay> -- <the files the branch changed>` is **empty** - every change is present and
   byte-identical;
2. `git diff --name-only <new-base> <replay>` names **exactly those files** - nothing else moved.

Together they say more than a tree comparison, because they are statements about the change rather than about the
whole tree. When the base has also edited one of those files, the pair still applies, but only after the hunks
are merged - and then the first diff shows the base's amendment and has to be read line by line rather than
accepted as empty. **An empty diff you did not expect is a dropped hunk, and an empty diff you did expect is a
proof.**

## Two partial-update paths that treat "absent" differently, neither destructive

Found on 2026-12-20 while sweeping response fields that are non-nullable over nullable
columns. Both are the opposite of that defect - they cannot 500 and they cannot lose data -
which is why they are recorded rather than fixed.

`routers/catalog.py:503` - `PATCH /medications/{id}` passes a full `model_dump()` to the
service, but `_apply_fields` ignores `None`, so a field the caller did not send is not
overwritten. The cost is the mirror of the tax-profile bug: an explicit `null` cannot clear
a field. Nobody has asked to clear one; the day somebody does, this line is why it does not
work.

`services/catalog_pipeline.py:891` - `PUT /catalog/medications/{id}/identity` filters every
`None` out of the body before calling `upsert_identity`, while that service documents a
key-present `None` as "clear this field". The router contradicts its own service's contract.
It is the same shape as the tax-profile bug in reverse and it is harmless only because the
identity fields are all required in practice; a caller who sends `{"barcode": null}` to clear
a barcode gets a 200 and no change.

## The catalog import is one transaction that dies with the process that started it

`pharmaos-api catalog-workbook` reads a 33,374-row workbook and writes the whole catalog in a
single transaction that takes about 22 minutes. There is no checkpoint and no resume: a run that
is interrupted - a restarted session, a closed laptop, a killed process - rolls back completely,
and the only evidence it happened is an empty batch table. The CLI does support `--limit` and
`--offset`, so chunking is possible, but each chunk is its own batch and nobody has yet decided
whether that is acceptable for the production import.

Measured on 2026-12-20: a run started at 11:56 died at 11:59 with the session, its transaction
was rolled back by the server stop, and `catalog_quarantine` held 0 rows afterwards while the
first, completed import's database held 5,818. The import that has been run is the one from
11:44, and it predates the `has_source_error` rule.

What a proper job looks like when it is built: chunks from the start, each committed with its own
batch id and a resume point, so an interrupted import reports where it stopped instead of
reporting nothing.

## has_source_error: 732 rows in the audit, 731 the importer can see, 8 that actually move

The workbook's QA_Audit sheet marks 732 rows `has_source_error = YES`. `quarantine_reason()`
flags 731. The missing one is not a rule that fails to catch a case: mapping every YES row to its
`source_row`, exactly one does not resolve - source_row 33375, one past the last of the 33,374
rows Inventory_Import contains. Either the audit sheet counts one row the export dropped, or its
numbering starts one later than the data. The other 731 all resolve and all flag.

The number that matters for the correction told to the owner on 2026-12-20: of those 731, 723 were
ALREADY out of the catalog under `no_licence_holder` - they were never imported, so saying "732
products are wrongly in the catalog" was wrong in the other direction. The rows that actually move
out of the accepted catalog are 8.

Rule applied to the whole workbook, with the importer's own function, no database:
accepted 27,548 | quarantined 5,826 (5,095 no_licence_holder + 731 has_source_error). The import
that ran: accepted 27,556 | quarantined 5,818, all no_licence_holder. Both partitions sum to
33,374.

## Backfilling a financial table means stepping around its own guard

`invoices`, `returns` and `customer_ledger_entries` are append-only: a trigger refuses UPDATE with
"correct invoices by a reversing entry, not by UPDATE", which is the rule the ledger depends on. A
migration that adds a column to one of them and has to fill it for existing rows therefore cannot
run as written - the first `UPDATE` is refused.

The precedent is `20261221000600_document_business_day.sql`: it disables the table's USER triggers
for the duration of the backfill and re-enables them inside the same transaction, so a failure
leaves them enabled and nothing half-filled. Any future backfill of a financial table must do the
same and say so in the migration, rather than finding a quieter way around the guard - and it must
leave the trigger enabled at the end, because a migration that quietly disables an invariant is
worse than the backfill it was written for.

Two things anyone probing this shape will get wrong, both found by hurting ourselves:

- The window is the transaction. `ALTER TABLE ... DISABLE TRIGGER USER` takes ACCESS EXCLUSIVE and
  holds it until commit, so no second connection can write a ledger row while the backfill runs -
  measured, not assumed: a second connection's INSERT blocked and died on lock timeout.
- A manual `DISABLE TRIGGER` that COMMITs is a persistent change. A two-line probe left the
  ledger's append-only guard off in a scratch database until someone noticed. The migration is
  safe only because it re-enables inside the same transaction; a probe that does not is not a
  probe, it is a schema change.

## A test that names a query it no longer describes: test_query_plans.py:227

`apps/api/tests/test_query_plans.py::test_sales_report_scan_is_index_backed` EXPLAINs a
hand-written query with a `created_at` range and asserts the sales report scans invoices by
`(branch_id, created_at)`. Since 9c94a94e the report filters `business_day`, so the query the test
explains is not the query the report runs. It passes because the query is hand-written: the test
proves a plan for a statement nobody executes. A stale claim, not a red test - it cannot fail, which
is why it went unnoticed. The repair is to EXPLAIN the report's own statement (or a copy asserted
against the source, the way the head-total probe does) and to name the index the report's
`business_day` filter actually uses.

## A route with no declared response model: GET /api/v1/audit/access-events

`apps/api/src/pharmaos_api/routers/audit.py` answers the access-events listing through
`success_envelope({...})` typed `dict[str, object]`, so the response has no contract: a screen that
needs a field nothing sends fails silently, and the response-model walk cannot check the route at
all. `tests/test_response_models.py::test_every_operation_declares_a_response_model` is red on it and
stays red until it is declared - it is not in `response_model_baseline.json`, because that file is for
routes that genuinely cannot declare one yet, and this one can: the payload is a fixed list of access
events with fixed columns. The repair is a `AccessEventOut` model on the route, the way `SaleOut`
sits on the POS sale route.

## A web-only push never starts the container gate, and nothing says so at the push

`gate-image.yml` is the only workflow with a path filter, and its paths are `supabase/migrations/**`,
`apps/api/**`, `Dockerfile.gate` and the workflow file itself (minus two negations for the record
files). `apps/web` is not in the list. So a commit that touches only the web app starts no container
sweep, and its only container measurement is one somebody remembers to dispatch. Measured 30 December
2026 on 17c35d98 - a commit touching `apps/web/harness/states/periods.mjs` and
`apps/web/src/app/(app)/finance/periods/page.tsx`: the push produced no gate run, and the run that did
exist (52769215121) existed because it was dispatched on `main`.

What does measure a web-only commit, both without a path filter: `ci.yml` on push to
`[main, integration, feat/enterprise-transformation, plan-execution, part0-gates]` - jobs "JS — format
/ lint / typecheck / build / i18n / tests", "Python lint ratchet", "Wheel · SBOM · OSV", "Migrations
up/down/re-up · seed freshness · double apply", "API gate verdict" - and `design-gates.yml` on the same
branches plus the 00:45 nightly, which runs the register's four quarters and the rendered gates. The
harness (`apps/web/harness/render.mjs`) is what a person runs locally before either.

**The rule, so it is not a thing to remember:** after a web-only landing that needs a container
measurement, dispatch `gate-image.yml` on `main` - `POST
/repos/.../actions/workflows/gate-image.yml/dispatches -d '{"ref":"main","inputs":{"workers":"1"}}'` -
and say so in the landing note. Do not widen the path filter: sweeping fifty minutes on every web
commit is a worse trade than one deliberate dispatch, and the relevance job still ends a dispatch of a
non-tip sha in seconds.

## A sweep that is superseded claims nothing, and a busy hour can leave the fix unmeasured

The container sweep takes 33 to 51 minutes (measured on the 30 December 2026 runs; one took 87). A
push to a watched branch during that window makes the run refuse, correctly, with

    SUPERSEDED  this run would have tested <sha>, which <tip> superseded on <branch> before the gate
    started; this run produces NO VERDICT and claims nothing

and the run reads `failure` while nothing has been measured.

**COUNTED, WITH THE QUERY BESIDE IT** - as counted at 14:43Z on 30 December 2026, from workflow
`gate-image` (id 473090036),
`GET /repos/zizoahmed50615-afk/pharmaos/actions/workflows/gate-image.yml/runs?created=>=2026-12-30T00:00:00Z&per_page=100`:

| what                                       |                                                                                  count |
| ------------------------------------------ | -------------------------------------------------------------------------------------: |
| runs created                               |                                                                                     81 |
| distinct commits with any gate run         |                                                                                     38 |
| `success`                                  | 9 runs, 6 distinct commits: 1d61509d, 61960b10, 7c269c94, b71ccc4c, d94e46e3, fcde5930 |
| `failure`                                  |                                                                                     45 |
| ... of those, SUPERSEDED with no verdict   |                                          19 (17 at the relevance job, 2 at claim time) |
| ... of those, measured-and-red (a verdict) |                                                     26 runs across 24 distinct commits |
| `cancelled`                                |                                                                                     26 |
| `in_progress`                              |                                                             1 (52769215121 on 17c35d9) |

These numbers move while the day runs: a count written in prose is stale by the next push, which is why
the query and the hour are above rather than a sentence asking to be trusted. An earlier version of
this section said 43 failures; the API said 45 ten minutes later, and both were true when counted.

**THE CANCELLED THIRD, NAMED.** 26 of the 81 runs were cancelled, and they are cancelled by the
workflow's own concurrency group: a newer push to the same branch starts a run and cancels the older
one for that branch, so a cancelled run is the price of pushing twice. **None of them hid a
measurement**: checked one by one, no cancelled run has a completed gate job - every one is either
cancelled at the job or has no gate job at all. A cancelled run is therefore not a lost verdict, it is
a verdict that was never started, and it is the cheapest of the three ways to learn nothing.

**THE SENTENCE FOR THE LAUNCH FILE, PRECISE:** on the six completed sweeps of 30 December 2026, chunk
24 and chunk 207 were red every time. Chunk 207's red was the manifest fix that had not landed, and
52769215121 - the first sweep whose TREE CONTAINS that fix - measures it GREEN (20 passed, including
tests/test_suite_manifest_matches_the_tree.py). Chunk 24 was never the month-close fix: **it has been
my own gate since 13:26, and the tree was red on it for six sweeps without anyone reading the line.**
The gate was right. The failure was that six sweeps said "chunk 24 red" and nobody opened the line.
"Fixed in 8a14dfcd" is not a statement any run has made - no run will ever name 8a14dfcd, because it is
no longer a tip; what a green 52769215121 certifies is a tree that contains the fix.

**WHAT THE LINE SAID, once somebody opened it:** `test_a_cashier_cannot_sign_a_month_and_the_close_is_
in_the_audit_trail` failed at `assert 403 == 200` with `E-AUTH-002 Permission denied: finance.periods`

- on the MANAGER's close, not the cashier's. The client fixture is one cookie jar: the test logged the
  manager in, read the figure, logged the cashier in to prove the refusal, and then sent the manager's
  CSRF token on a session that was now the cashier's. The manager's close was refused because it was the
  cashier asking. The product was correct the whole time.

## A test that logs in twice measures the second actor, and passes for the wrong reason

The cookie-jar defect above is a class, so it was swept rather than fixed once. A scan of every test
that logs in more than once, flagging any request that carries one actor's CSRF token after another
actor's login has replaced the session, found THREE in the tree at 1150a1e:

| file                                             | test                                                                     | stale token                                                                                                          |
| ------------------------------------------------ | ------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `test_a_reversal_is_dated_in_the_open_period.py` | `test_a_cashier_cannot_sign_a_month_and_the_close_is_in_the_audit_trail` | `manager_csrf` (the red above)                                                                                       |
| `test_customers_m5.py`                           | `test_crud_permission_tiers`                                             | `cashier_csrf` - "cashier can VIEW but NOT edit" was being answered by `data_entry`, which fails both the same way   |
| `test_user_permission_grants.py`                 | `test_a_grant_widens_what_the_api_allows_on_the_next_request`            | `viewer_csrf` - the two assertions the test exists for were answered by the ADMIN, who holds `settings.roles` anyway |

The third is the worst of the three: it was green, and it proved that a grant widened what an admin
could do. The repair in all three is the same and it is not a re-login: the actor's cookie jar is
saved before the switch and put back before the request, because the claim being tested is that the
EXISTING session sees the change. After the repair the same scan reports zero.

## A ref whose sha is in the verdict record is never deleted without a permanent anchor

Measured 30 December 2026, run 52769215121, chunk 102: `test_the_record_is_a_commit_this_repository_
knows` failed with "the record ref names c5194489db26, which is not a commit in this repository: the
record was copied from another tree, or the branch was rewritten. Re-run the gate." The sha was a
probe branch's, its red verdict had been carried back to `api-gate-record`, and deleting the probe
branch made the record name a tree nobody can fetch. The deletion was right; what was missing is that
the record depends on the sha staying reachable.

Three things now hold it:

- **The anchor.** `git tag record-anchor-c5194489db26 c5194489db26 && git push origin
record-anchor-c5194489db26` - a tag, not a branch, because a branch invites work and a tag says what
  it is. The record keeps naming the tree it measured; re-pointing it at a different commit would be
  the same defect one level up.
- **The fetch.** `gate-image.yml` fetches `+refs/tags/record-anchor-*` into the clone beside the record
  refs, because a tag on the remote and absent from the image is the same red one layer down.
- **The check at write time.** `record_gate_verdict.py` now walks every verdict on the record ref and
  resolves each sha before it calls the record sound, exiting 3 with the names when one does not
  resolve - so the person who can anchor it is told while they are still there, instead of a sweep
  discovering it days later.

**WHY THEY WERE SUPERSEDED, from the commits rather than from memory** (each superseded run paired
with the first commit pushed after it started): 13 of the 17 were superseded by a genuine product
commit - a UI fix, a cutover feature, a merge of a ten-commit lane, a copy rewrite, a test. One was
superseded by a docs-only commit (`c5891c1`, "docs(part8): the switch-day runbook"), two by
gate/tooling commits (`fcde593` "fix(gates): a red sweep names its reds where the recorder can read
them", `2db8283` the installer's UTF-8 BOM), and one by a mixed copy-register reader change. So
batching the docs and tooling commits would have saved at most three of the seventeen: the cause is the
commit cadence against a 33-to-51-minute sweep, not the size of the commits. That is why the answer is
the quiesce rule and not a batching habit.

**The rule for a certification, in one sentence:** a certification is not a commit, it is the last
commit - quiesce the branch, dispatch the gate on the tip, and do not count any commit whose run was
superseded or cancelled as measured, whatever the landing note says.

## A ratchet's floor is a number with a tree behind it, and twenty-five ratchets do not have one

`check-ratchet-hygiene --prove-pins` (added 30 December 2026) resolves every ratchet's
`measured_at_commit`, checks it out in a throwaway worktree, runs that ratchet's own command there, and
requires the number it prints to be the number the file claims. Exit 0 every pin proved, 1 a pin
printed a different number, 2 at least one pin could not be proved. Its first run on 17c35d9:

- **`title-facts.ratchet.json` names `a5866839`, and that commit does not exist.** Not a shallow clone:
  the GitHub API answers "No commit found for SHA: a5866839" for it. Its floor of 2 has no tree.
- **`row-counts.ratchet.json` (pin `a3441b67`), `three-states.ratchet.json` (pin `202a64e0`) and
  `date-render.ratchet.json` (pin `d0a59b5`) carry a pin but no numeric `max`** - `rows`, `identities`
  and `count` respectively - so there is no number a run could be compared against. Their pins can be
  neither proved nor disproved as written.
- **Twenty ratchets declare no `measured_at_commit` at all**: icon-order, bidi-isolation, copy-register,
  date-inputs, display-formatting, dynamic-keys, gate-subjects, hardcoded-colour, logical-direction,
  money-render, numeral-system, primitives, register, screen-states, state-copy-literals,
  state-hierarchy, state-pages, state-shape, token-params, use-before-define.

One proved (`nested-reads`, "nested-reads: 0" at 31548d3d), four not provable, twenty pinless. The
repair for each class is different: a pin that does not resolve is re-measured and re-pinned on a tree
that exists; a ratchet with no `max` needs the number it governs named; a pinless ratchet is either
given a pin or declared as a ratchet with no floor to reproduce. Until then the floors above are
claims, and `check:ratchet-pins` says so on every push and every nightly rather than passing quietly.

## The API gate's claim now records whether it was the tip when it claimed (fixed 30 December 2026)

`apps/api/scripts/write_gate_claim.py` writes `sha`, `run_id`, `written_at`, `expires_at` - and, since
30 December 2026, `tip_at_claim` and `tip_checked_at` beside them. Before that, a claim could not
distinguish "claimed while this was the tip" from "claimed after the branch had moved", which is
exactly the distinction a superseded sweep turns on: the run that refuses with SUPERSEDED refuses
because it compared the tip at claim time, and until the claim recorded that comparison a reader had to
take the refusal's word for it. This is a fix, not a fragility: it is written down here because the
next person to read a claim file should know which fields can be trusted to answer that question, and
because a field that answers "was this the tip" only started existing today.

## A step that reported success while carrying nothing (fixed 30 December 2026, and read correctly once)

The workflow learned at the RUN level that a sweep which measured nothing must not read as green, and
left the same lie one level down: the step "Carry the completed verdict back, red or green" reported
`success` on cancelled runs while writing no verdict at all. Measured on 52655797281 (44c412d9,
created 01:59:32Z) and 52658598733 (b243e08a, created 01:56:09Z): the gate job was cancelled, the
recorder printed "refusing: the gate's output has no completed sweep ... so there is no verdict to
record", and the step went green over it, so neither sha had a verdict and both read as though one had
been carried.

**It was fixed at b62dadf, 04:56 on the same day**, and the fix is proved by the runs on either side
of it: 52698769860 (121be66e, created 06:56:48Z) is the same situation - cancelled gate job, no
verdict - and its carry-back step reports `failure`, which is the correct answer. The recorder itself
refuses an empty log with exit 1, checked directly: "refusing: the gate's output has no completed sweep
(no 'api gate: N green, M red' summary with every chunk accounted for), so there is no verdict to
record", exit 1.

The lesson is the one this file keeps recording in different clothes: a fix applied at one level of a
system is not a fix at the level below it, and the only way to know which level a reader is looking at
is to check a run on each side of the change. The two green steps are real and they are historical -
which is why a count of "green steps" without the commit that wrote them is not a count of anything.

## Two reds, two classes, and only one of them was a class (30 December 2026)

The container sweep 52769215121 came back with two red chunks on 17c35d98, and they were not the same
kind of thing. Written down because the temptation is to call both "the month-close row" and learn
nothing from either.

**Chunk 207 was a fix that had not landed.** The suite manifest did not list a test file, the guard
caught it, and 52769215121 - the first sweep whose tree contains 8a14dfcd - measures it GREEN. A red
that a landing closes.

**Chunk 24 was the test suite measuring the wrong actor**, and the sweep of that class found two more
tests that were GREEN while proving nothing: `test_crud_permission_tiers` asserted "cashier can VIEW
but NOT edit" against a `data_entry` session, and
`test_a_grant_widens_what_the_api_allows_on_the_next_request` proved that a grant widened what an
ADMIN could do. 98 test files log in more than once; 3 carried a stale token; 5 make a bare request
that runs as whoever logged in last; ~64 are right because the author was careful - **correct by
habit, not by proof**, and habits do not survive the next person. `check:test-sessions` is the
instrument now: the defect arm fails (0 left, and it must stay 0) and the weak arm prints its count so
a growth in "answered by whoever logged in last" is visible.

**AND THE SCOPE THAT WAS EMPTY, said plainly:** a sweep of every test that touches `/finance/*` found
nothing else. `test_expenses_m9.py` and `test_drawer_movements_w2.py` are refusal assertions and
correct; `test_period_screen.py` seeds `branch_manager`; the reversal test is the manager at the tip.
No file reads a periods or finance figure as a refused role expecting 200. The red was one test, and
the class behind it was the cookie jar, not the permission gate.

## A verdict's sha can be absent from a clone and present in the repository

Measured 30 December 2026, run 52769215121, chunk 102. `test_the_record_is_a_commit_this_repository_
knows` runs `git rev-parse --verify --quiet <sha>^{commit}` inside the gate's own checkout, and the
checkout is `actions/checkout` with `fetch-depth: 0` - the full history of the pushed ref, not every
object in the repository. A verdict for a commit whose branch was deleted resolves on github.com and
in no clone, so the test read its own clone and accused the record. All 36 verdict files on
`api-gate-record` (33 distinct shas) resolve in the repository; the absence was the clone's.

Two things came out of it. The tag `record-anchor-c5194489db26` makes the object reachable from a ref
the checkout fetches, and `gate-image.yml` fetches `+refs/tags/record-anchor-*` explicitly beside the
record refs - belt and braces, because `fetch-depth: 0` already brings tags and a fetch that depends
on somebody remembering which is doing the work is the same class of defect. And the assertion's
message now distinguishes the two absences and gives advice that can succeed: "not in THIS CLONE ...
Re-running the gate will not do it - the next run produces the same clone", with the fetch and the
anchor as the two routes. A permanent red with advice that cannot be followed is worse than no check.

## A plan row said "recorded" and nothing in the suite had ever run that path

`cutover_import` records cash, stock and capital as DRAFTS through `opening_balance_service.save_draft`

- `_record_operational_openings`, called from the importer for the rows whose side is one of the three.
  The plan's row 5.14 said so, and no test had ever executed it: `test_cutover_part7`'s 7.6 test asserts
  the customer and supplier drafts only, the sample workbook it imports has no `OpeningBalances` sheet at
  all, and `test_opening_balances_operational` / `test_opening_balances_export` create their five drafts
  with a helper rather than through an import. A sentence true of the code and unproven by the suite is
  the same shape as a ratchet pin nobody can check out. `test_a_cutover_records_cash_stock_and_capital_
as_drafts` now runs the real importer over a workbook that carries the sheet, and its first execution
  is a container sweep.

One fact that settles the screen's shape: `saveOpeningDraft` is defined at `lib/api.ts:6268` with zero
callers anywhere in `apps/web`, so no screen can enter ANY of the five sides. The cutover import is the
only path that records them, which is why the opening-balances screen is read-only and why that is a
fact about all five sides and not only the three.

## The JS job has not completed on a main sha since midday, and two lint errors sat in it unread

Reported by another lane at 17:08 on 30 December 2026, from CI 52773819510 on bcf5b5d: the JS job
failed with `no-useless-escape` in `apps/web/harness/states/periods.mjs:233` and `'reading' used
before it was defined` twice in `apps/web/src/app/(app)/finance/periods/page.tsx`. Both files are on
main. The run that named them was not main's.

**The JS job failed on main at 14:35, 14:46 and 14:59 and nobody acted on any of them.** Run
52768890813 on 17c35d98 finished its JS job at 14:35:40, run 52770911762 on e18649c4 at 14:46:53, run
52770242025 on 3dc67128 at 14:59:28 - all three failures. By the time one was read, the tree had been
carrying four findings for five hours, and two of them were in files touched earlier the same day.

**CORRECTION, and it stays here rather than being quietly rewritten.** An earlier version of this
section said "the JS job had not completed on main since d94e46e3 at 12:52", and that sentence was
false. It was written from a run list that happened to show only cancelled and queued runs, and it was
the parent's sentence before it was mine. The true shape is worse and more useful: the gate RAN, FAILED
and nobody listened - which is not the same failure as an instrument that never spoke, and is the same
shape as chunk 24 being red on six sweeps with nobody reading the line. A fragilities file that
rewrites its own claim without saying so is worth less than one that records the correction.

**Both were real, and one of them changed what a capture compares.**

- `'reading' used before it was defined` (page.tsx:89, :97): `const reading = readingQuery.data` was
  declared sixty lines below the `closeMutation` closure that reads it. The mutation only runs on a
  click, so it did not throw - but a binding that is legal by accident is one refactor from a temporal
  dead zone, and the closure reads it on the line that builds the close request. Hoisted above the
  mutation.
- `no-useless-escape` (periods.mjs:233): the line sits inside a TEMPLATE LITERAL that is injected into
  the page, so `\s` in the source became `s` in the code the browser ran: `.replace(/s+/g, ' ')`
  collapsed runs of the letter s instead of whitespace. The body-text normalisation every assertion in
  that fixture compares against was therefore wrong - not fatally, because Arabic body text carries
  few Latin s characters, but wrong. **A frame whose fixture normalises the wrong thing is evidence of
  a slightly different screen than the one it names**, and this was the fixture that produced the
  refusal frame read at 16:19. The escape is now `\\s`, which is `\s` in the generated code.

**Proved by rendering, not by typechecking:** `npx tsc --noEmit` exits 0, `npx eslint` on both files
reports no errors, the harness bundle builds (provenance id 6295cc65a00341da, sourceCommit
01a9ec24), and `?page=periods&role=branch_manager` renders ten frames at both widths without throwing.

## "Chunk 24" meant three different assertions in one day

Read from the verdicts, 30 December 2026: `test_a_reversal_is_the_only_row_a_closed_month_accepts` was
the red on c5194489; `test_a_cash_reversal_of_a_closed_month_needs_a_drawer_that_is_open_now` on
2c146d23, 49999f48 and 063ccc59; `test_a_cashier_cannot_sign_a_month_and_the_close_is_in_the_audit_trail`
on 17c35d98. Same chunk, three assertions, because the file was being rewritten between sweeps. So
"chunk 24 is red" is not a stable identity - it is a file range that means whatever the file happens to
assert at that sha, and a reader tracking it across a day would conclude one defect persisted when three
different ones came and went.

**A chunk number is a scheduling unit and a test name is a fact.** The recorder now writes the failing
tests into the verdict beside the chunk list - `red tests: tests/x.py::test_y; ...`, capped at twelve
with the rest in the run's artifact - so two verdicts can be compared for whether the red is the same
red. Proven on a synthetic log: the record reads `red: 24, 102` then `red tests:
tests/test_a_reversal_is_dated_in_the_open_period.py::test_a_cashier_cannot_sign_a_month_and_the_close_is_in_the_audit_trail;
tests/test_gate_last_green.py::test_the_record_is_a_commit_this_repository_knows`.

## Three failure messages in one day named a fix that cannot be run

A red is read by somebody who is already having a bad day, and its message is the only instruction
they get. Three messages in this tree, all found on 30 December 2026, named an action that cannot be
performed, and in each case the reader's only way forward was to know better than the instrument:

| where                                                       | the message                                                                                             | why it cannot be run                                                                                                                                                                                  |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `apps/api/tests/test_gate_last_green.py:323`                | "Re-running the gate will do it - the next run produces the same clone."                                | The word that was lost in a rewrap is `not`. Re-running is the one action that cannot help: the record is stale for that sha and a second sweep of the same tree writes the same verdict.             |
| `apps/api/tests/test_suite_manifest_matches_the_tree.py:63` | "Regenerate with `bash apps/api/scripts/run-suite-manifest.sh --write`."                                | `--write` refuses with exit 78, because a manifest is a measured budget and the script cannot time the suite. The same file says the right thing twenty lines later, at the chunk-coverage assertion. |
| `apps/api/scripts/check-suite-population.py:145`            | "Regenerate with `scripts/run-suite-manifest.sh --write` in measurement mode, never from a file count." | There is no measurement mode. The writer that would time each file sits behind `if false` in that script, and its refusal text says so.                                                               |

The repair is not the three sentences. It is the rule they broke: **a failure message is part of the
instrument, and it is tested by whether the command it names can be run.** Each of these was written
by somebody who had just discovered why the obvious fix is wrong, and each of them then printed the
obvious fix anyway. The manifest gate is the clearest case, because the file contradicted itself: line
63 named the command, line 82 explained that the command refuses.

What to do instead is now stated in both places: add the file to `tests/suite-manifest.json` by hand,
in the chunk that holds files of similar cost, and let the test prove the hand edit was complete. The
population check says the same. `test_gate_last_green.py` says the record is stale for that sha and
only a sweep of a new commit produces a new one.

This sits beside the always-red chunk above because they are the same failure at two removes. A red
that has been red forever teaches its reader to stop reading the message. A message that recommends
something impossible teaches the reader to stop believing the instrument. Both end with a gate that is
still running and nobody listening to it.

## A run that is working and a run that is dead look identical from the outside

Measured 30 December 2026: two container gates, 52781270945 on d28e7da and 52786920505 on 87def4a,
each showed "in_progress" with a run timestamp that had not moved for 42 and 16 minutes, and the
instruction that followed was to cancel one of them as hung. Neither was hung. GitHub does not update a
run's timestamp while a step is running, the log API answers BlobNotFound for a job that has not
finished, and the step both runs were inside - "Run the gate inside the image" - is the one step that
takes 33 to 51 minutes.

What tells a working run from a dead one is the STEP's own `started_at`, read against that step's known
duration: step 7 started at 15:37:48Z, so at 16:19Z it was 41 minutes into a step whose measured range
is 33 to 51 minutes. What does not tell them apart, and reads identically for both: the run's status,
the run's `updated_at`, the absence of a log, the absence of a verdict, and the queue's silence.

Two rules come out of it. Before cancelling anything for silence, read the step's `started_at` and
compare it to the duration that step has taken before, because a cancel pressed on silence kills a
measurement. And say what a cancel did: "cancelled, it measured nothing" is false for a sweep cancelled
mid-run, because it measured chunks and threw them away, and "cancelled, it produced no verdict" is the
true sentence, since the census counts runs by what they produced.

The run in question finished 44 minutes after it started, three minutes after it would have been
cancelled. So the rule has to be "compare against the known duration", not "wait N minutes": N was
chosen from the same silence that fooled the reader.

## A field added to answer a question, answering a different question, two lines above the answer

30 December 2026, d28e7dab's verdict file, first four lines, verbatim:

```
verdict: red
red: 24 (FAILED tests/test_a_reversal_is_dated_in_the_open_period.py::test_a_cashier_cannot_sign_a_month_and_the_close_is_in_the_audit_trail)
red tests: none named in the log
skipped: 15
```

Line 4 is false and line 3 proves it, in the same file, two lines apart. The `red tests:` field exists
because "chunk 24" meant three different assertions in one day, and it reported an absence that its own
neighbour contradicted on the first run it ever had.

The cause was two parsers over one log. The chunk line came from the gate's final-state line, parsed by
a regex that finds a red chunk anywhere on it. The test names came from a second regex over the same log
anchored at line start, `^FAILED\s+(\S+?::\S+)` with MULTILINE - and a pytest `FAILED` line reaches
the job log indented under its chunk (`    17:FAILED tests/...`) or behind the gate's own prefix
(`FAIL  api gate: chunk 24 -> FAILED tests/...`). It matched nothing, and the writer reported that
nothing as a fact about the sweep.

The fix is not a wider regex. The ids are now read out of the red line the recorder had already parsed,
so one line cannot disagree with another: the source that named the chunk names the test. A red chunk
the gate could not name at all is reported as that chunk's own absence ("chunk(s) 52 reported no FAILED
line"), not as "none named in the log", because those are two different facts and the second one was
never true.

The test that catches it compares the two answers instead of testing each alone: the record's `red:` line
and its `red tests:` line must name the same test, on a log whose FAILED lines are indented and
prefixed. Testing the parser and testing the writer separately would have passed all day.

## Three container sweeps can run at once, one per tip, and each is legitimate

Measured 30 December 2026: 52776620910 on 9b3b3dc, 52776983932 on 01a9ec24 and 52777133140 on 59830d71
were in flight together, each claimed while it was the tip, so each will produce a verdict for its own
sha. Nothing needed cancelling. It is the price of a commit cadence faster than a 33-to-51-minute
sweep, and it belongs beside the census rather than being discovered later as three reds that look like
a pattern.

## The manifest fix is measured now

The suite-manifest red stood on six sweeps and 52769215121 - the first sweep whose tree contained
8a14dfcd - measured it GREEN: chunk 207 passed, 20 tests including
`test_suite_manifest_matches_the_tree`. "The manifest fix is unmeasured" was true until that run and is
not true now. Chunk 207 does not appear in the verdict at all.

## A conflict resolved by rewriting a file the other side also owns is a diff that hides itself

30 December 2026, rebasing `installer-rehearsal-licence` onto main for the restore gate. The one
conflict was `apps/api/tests/suite-manifest.json`, a 553-entry file both sides had touched. The
resolution was right in content and wrong in form: the file was loaded as JSON and written back at
two-space indent, while main's copy uses one space. A four-line addition became a 2,700-line diff, and
every line of it was whitespace.

Nothing would have failed. The JSON parses, the partition test passes, the gate reads the same chunks.
What breaks is the next reader: `git log -p` on that file stops being usable, and the next real change
to it arrives buried in a rewrite that looks like a decision somebody made. The rule is to take their
bytes, insert yours, and then check that the diff is the size of your change. If the diff is the size
of the file, nothing was resolved; the file was replaced.

## A check that reads the working tree measures what is not yet written, not what is about to ship

30 December 2026, the opening-balances batch. `tools/design-rules/check-format.mjs` built its "files this
batch touched" set from `git diff --name-only HEAD` plus staged plus untracked. That set is empty on a clean
checkout, so the gate printed "(0 touched)" and passed on a commit that had just landed
`apps/web/src/lib/i18n.ts` unformatted - one line of the lane's own new key, wrapped by hand where it fits.
CI is always a clean checkout, so CI could not see it either. The hole is not that a lane forgot to run
prettier; it is that the population was the wrong population, and every future commit touching that file
would inherit a formatting diff nobody wrote.

The fix is the population, not a stricter message: the batch is now the union of what the tree has not
committed and what the HEAD commit itself changed (`git show --name-only --pretty=format: HEAD`, which also
names the root commit's whole tree). The success line prints both halves - "2 touched: 1 uncommitted, 1 in
HEAD" - so a reader can see which population answered, and an empty set can never be mistaken for a pass
again. The general lesson outlives the gate: any check whose input is the working tree answers a question
about a tree that does not exist yet. When the thing being judged is a commit, read the commit.
