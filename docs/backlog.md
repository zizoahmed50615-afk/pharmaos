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

## The sale route's dispense-log writer still costs one avoidable read

Recorded 2026-12-26. `POST /api/v1/pos/sale` costs 37 queries against a baseline that read 34
before the EDA dispense log existed. Three statements are the feature's own cost and are named
beside the number in `apps/api/tests/route_query_baseline.json`: one grouped read of the pack
serials by batch (what tells the log how many packs were scanned), one read of
`medication_packaging.is_default_sale` (whether the line was sold at pack level, which decides
whether units and packs are comparable at all), and the INSERT of the log row.

The second of those is avoidable: the sale has already loaded those packaging rows while it
priced the lines, and `tt_service.record_dispense_lines` loads them again by id. Threading the
rows the caller holds into the writer takes the route to 36.

Done means: the packaging read is gone from the writer, the budget reads 36 with its reason
updated, and the dispense-reporting tests still pass - they are the ones that would notice if a
line's pack level were read from the wrong place.

## check:frame-height is deleted: its subject moved into the served-route capture

Recorded and done 2026-12-26. The gate asked whether the reports frame fits its height at 1024,
and it could no longer run: it imported `harness/states/reports.mjs`, a module nobody shoots and
which no longer exists.

The question is still asked, by the thing that actually renders the product: every served-route
capture records `documentHeight`, `frameClipped` and the clipped count, and tonight's review frame
carries `frameClipped: false` and `clipped: 0` as assertions read back through the harness. Two
places asking one question is how a gate ends up pointed at a deleted module and stays green
because nothing runs it, so the gate is gone and the rig owns the question.

Deleted with it: the npm script and `harness/check-frame-height.mjs`.

## pre-push covers 6 of the 53 register gates CI runs, and 0 of CI's other eight steps

Measured 2026-12-27 on 3d2c6d00, because the same class of gap produced two red CI runs in fifteen minutes
while pre-push was green both times: `black` on a Python test a patch brought, and a raw design literal
(`w-[34rem]`) in a screen. Neither was exotic. Pre-push simply was not looking.

WHAT PRE-PUSH RUNS (22 steps before tonight, 23 after the web lint): typecheck, check:i18n, check:copy-register,
check:perm-coverage, check:permission-strings, check:three-states, check:manifest, check:api-contract, the ruff
ratchet, black, check-migration-ids, check-money-rounding, check-test-isolation, check_duplicate_definitions,
check-sale-session, check-schema-parity, check:models-match-migrations, check-null-on-error,
check-numeric-isolation, check-error-subjects, the ten API invariants, and harness lint+parse.

WHAT THE CI `js` JOB RUNS, step by step, and whether pre-push does it:

1. The release ref the trust-set gate reads NO - a git fetch of a named ref; pre-push reads the local tree
2. Design gates (34 distinct check:\* gates) PARTLY - 6 of them: api-contract, copy-register, manifest,
   perm-coverage, permission-strings, three-states
3. The secret scanner proves it can fail NO - tools/guards/secret-scan.py --plant
4. The gates the register does not run (20 gates) PARTLY - the same 6 are the overlap; 47 of the 53 distinct
   gates in steps 2 and 4 are not run before a push
5. PowerShell parses (every tracked .ps1) NO - needs pwsh
6. Render the harness bundle the rendered gates use NO - needs the bundle build
7. pnpm test under UTC, Africa/Cairo, Kiritimati NO - pre-push runs the ten API invariants, not the JS suite
8. The Arabic font the app declares NO - needs the font installed
9. Icon side check NO - renders
10. Receipt print gate NO - renders

THE COUNT, so the next green reads honestly: pre-push covers 6 of the 53 register gates CI runs in its two gate
steps, and 0 of CI's other eight steps. A green pre-push means "the cheap gates and the ten API invariants pass",
not "CI will pass".

WHAT CLOSED TONIGHT: the class that produced both red runs. `web lint (changed files)` now runs eslint over every
changed apps/web/src file with CI's own config, and `harness lint+parse` still covers the harness - both scoped to
what differs from the pushed tip, both filtered to files that still exist, so a deletion is not a parse error.

WHAT IS LEFT, in the order worth doing: the 47 register gates that need no browser, no database and no font can
run before a push the same way the 6 do (they were wired into CI for exactly that reason); then the three
rendered steps (6, 9, 10) and pnpm test, which are the genuinely slow ones and belong behind a flag rather than
in every push.

---

# Four things the register knows and does not say (28 Dec 2026)

Written after a night of closing the class where a gate's red is its own instrument. Each entry below is a
fact measured tonight, recorded here so the next reader does not have to rediscover it. None of them is a
plan; they are what is outstanding.

## 1. The floor audit: a floor applied to both widths explains itself or it splits

A floor is where a stale layout hides, because it looks like a measurement. The rule from tonight: a floor
applied to both widths carries a sentence saying why the population is the same at both, or it splits into
two floors each derived on its own layout. `check-target-size` is the standard - its header records a 1440
floor of 32 chosen for a mouse against a 390 touchscreen, with provenance for both. `check-receipt-print` is
the warning - "its floor had been set to zero. A floor of zero is a pass the gate writes for itself."

What the audit found in `check-bidi` (the only gate audited so far), from one full run:

- 33 of 54 rows carry NO FLOOR AT ALL ("no floor set"). They are the `default only` state of sixteen pages
  at both widths, and a row with no floor cannot refuse: it measures whatever it measures and passes.
- 1 row measures at twice its floor or more: `pos/default at 1440` measures 10 against a floor of 5. The
  floor was right when it was taken and the population has since doubled; a floor that low cannot tell a
  thin page from a full one.
- The five pos panel rows at 1440 measure 26 against a floor of 15 (margin 11) while the same rows at 390
  measure exactly 14 against 14 (margin 0). The per-width pair states both populations, so the pair is
  itself the sentence - but the 1440 half is 11 short of what is on the screen.
- `settings` measures 15 against 11 at BOTH widths, and `exchange/figures` and `exchange/result` measure 4
  against 5 at BOTH widths. Those four numbers are the same at both widths, so they are not layout-shaped:
  the populations really are equal, and the floors are simply stale by a small margin.
- `pos/customer` was the one genuinely layout-shaped floor (15 and 14 against a population of 1 at both
  widths). It now measures six declared facts at both widths instead of a count.

STILL TO AUDIT: `check-icons` (min 3 per state), `check-contrast-rendered` (8, 4, 20, 20), and the
single-number floors in `check-font-weights`, `check-gate-subjects`, `check-gate-manifest`.

## 2. Fourteen declared dialog rows with no reachable trigger

`check:dialog-reach` declares 26 rows over 13 dialogs and two widths. Fourteen of them are neither judged
nor scoped out: the probe finds no visible, enabled trigger for the dialog on that screen at that width
(`cashier/close-session`, `cashier/cash-in`, `pos/below-cost` and others, at both widths). Since 28 Dec 2026
the gate REFUSES over them instead of printing PASS - `harness/judged.mjs` is the shared rule.

This is a harness finding, not a verdict about the product: nothing has ever exercised those dialogs. The
work is to give each one a reachable trigger in the harness, or to declare it out of scope with a reason
that is about the screen rather than about the probe. `DECLARED_SCOPES` in `check-dialog-reach.mjs` stays
empty until a row is proven unreachable for a reason about the screen.

## 3. The EDA transport message: a product question, parked

The compliance screen told an Arabic-speaking pharmacist, in English, that "the EDA reporting transport is
not written yet: every event is refused and stays queued". Since 28 Dec 2026 the API reports a code
(`eda_transport_not_written`) and the screen renders it in Arabic, keeping the fact and adding what the
reader can do (ask the supplier to activate the channel).

WHAT IS NOT DECIDED, and is the owner's: whether a pharmacist should see that message at all.

- (a) Keep it on the compliance screen as it is now. Cost: a pharmacist reads a fact about missing
  infrastructure that is not theirs to fix. Benefit: nobody mistakes a queued e-receipt for a reported one.
- (b) Move it to a setup-time message plus a status chip on the compliance header. Cost: the message is
  one navigation away from the screen where a sale is refused. Benefit: the compliance screen stays about
  the sale, and setup is where an owner acts on it.
  This is parked behind the EDA legal work the owner deferred; it is recorded, not raised.

## 4. The per-chunk verdict cache: a paragraph, not a project

An API gate run measures 217 chunks in about 43 minutes (queue 12s, execution 42m40s, run 52211854470). A
cache keyed by chunk could shorten that, and it must be keyed by a HASH OF THE CHUNK'S ACTUAL INPUTS - the
source files it exercises, the migrations it applies, the fixtures it reads - never by a declared list. A
declared list is a claim, and the first file a chunk reads without declaring it turns the cache into
"measured elsewhere" with extra steps, which is the defect the gate exists to catch. It would also have to
prove itself: a changed input forces a re-run, a deleted chunk invalidates rather than disappears, and the
key includes the tree hash so a rebase cannot inherit a verdict. Until then, 43 minutes is cheap enough
that the loop is closed by having the verdict land on the sha the push produced, not by caching it.

## 5. A floor splits by width, and a fact list splits the same way

The bidi gate learned this twice. A floor applied to both widths either explains itself or splits (the cart
row keeps 14 at 390 and 15 at 1440, and the customer row became six named facts because at 390 the sheet
replaces the cart the floor was measured on). The 33 default-state rows learned it a third time on 28 Dec
2026: at 390 the home alert is three painted lines where 1440 draws one, inventory is four lines where 1440
draws one, and purchases say «الإجمالي:» at 390 and stand alone at 1440. A single list reported a layout as a
missing fact, which is the same false alarm a shared floor gives - so a fact list is declared per width, and
the reason goes beside the second list, not in a commit message.

## 6. Fourteen dialog rows nothing has ever opened

check:dialog-reach refuses the register on 8618a94f: 12 passed, 0 failed, 14 not run of 26 declared rows
over 13 dialogs and 2 widths, every one of them "no visible, enabled trigger matched (no panel)".

cashier/close-session @320, @390 cashier/cash-in @320, @390
pos/below-cost @320, @390 pos/price-changed @320, @390
pos/sale-unresolved @320, @390 purchases/plan-change @320, @390
purchases/plan-reject @320, @390

This is a harness gap with a count, not a broken gate. Each row declares a dialog and an action inside it;
none of those dialogs is reachable from the frame the harness mounts, so the row has nothing to look at and
says so instead of passing quietly. The work is one trigger at a time - a state file that opens the dialog
the way a cashier opens it - and each one is proven by a frame that shows the panel and the action inside it,
not by the row turning green.

The order to take them in is the order a shift meets them: cashier/close-session, cashier/cash-in, then the
three POS dialogs, then the two purchases ones. Until each lands the register stays red on this row, which is
the correct state: a declared row nobody can reach is a promise, not a measurement.

## 7. The scheduled gate that held the runner for a run nobody needed

Measured 28 Dec 2026, in one afternoon's numbers: the scheduled API gate fired at 07:05Z on 891f4c78, which
was the tip at that moment. A push at 07:24 superseded it 19 minutes into a 43-minute sweep, and the
push-triggered run for the new tip then sat in the queue for 23 minutes - created 07:24:06Z, its first job
started 07:47:15Z - because both runs share the concurrency group `gate-image-${github.ref}` and the group
does not cancel.

So the shape is not "the schedule measured a stale commit". It measured the tip when it fired, and the
relevance job is at the START of the run, where a commit that is superseded mid-flight cannot be seen. Two
changes, both small, neither urgent:

- PUT THE SCHEDULED RUN IN ITS OWN CONCURRENCY GROUP. A push run and a nightly run of the same gate are not
  two attempts at one thing; they are two measurements of two shas, and serialising them only delays the one
  whose verdict the release needs. A separate group lets the push run start immediately instead of waiting
  out a sweep of a commit that is already history.
- RE-CHECK RELEVANCE AFTER THE QUEUE WAIT, not only before it. The check is cheap and it is already written;
  it just runs too early to catch the case that actually cost the 23 minutes.

The alternative the owner offered - firing the nightly at a quieter hour - hides the queue rather than
fixing it: a quiet hour is still an hour when a push can land.

## The checks that need an environment, and what each actually needs

Recorded 2026-12-30, while closing the orphan-gate inventory. Nine check scripts cannot run in a
plain source checkout. Reading every caller rather than the file names changed the answer for five
of them: the inventory called them orphans because it looked for a package script, a wrapper and a
workflow, and it did not read `apps/api/scripts/gate-api.sh` or `tools/preflight/pre-push.sh`.

**Already invoked, and where.** `check_models_match_migrations.py` is not a script of its own: it is
the checker `check:models-match-migrations` runs (tools/design-rules/check-models-match-migrations.mjs
resolves it by path), so it runs in `check:all`. `check-arabic-search.sh`,
`check-xfail-reaches-assertion.py` and `check-money-rounding.py` run inside
`apps/api/scripts/gate-api.sh`, which gate-image.yml runs on a push. `check-schema-parity.py` runs in
`tools/preflight/pre-push.sh --stage db`. `pre-push.sh` also runs `check-migration-ids`,
`check-sale-session`, `check-test-isolation`, `check_duplicate_definitions`, `check-null-on-error`,
`check-numeric-isolation` and `check-error-subjects`.

**The gap that remains is pre-push.sh itself.** It is a command a person types, not a hook: `.husky`
carries `pre-commit` and `commit-msg` and no `pre-push`. So every check whose only home is
pre-push.sh runs when somebody remembers, which is the defect the orphan work was about. The ones
that can run on plain node or plain Python are steps of `check:all` or of the CI lint job now
(check:migration-ids, check:sale-session, check:test-seeds, check:error-subjects,
check:null-on-error, check:numeric-isolation, check:small-type-content, check:compliance-adapters,
check:ratchet-hygiene, check:duplicate-definitions, check:test-isolation). The rest are below.

- **check-schema-parity.py** - needs a migrated PostgreSQL database and SQLAlchemy; asks whether the
  live database has the schema the models declare. `pre-push.sh --stage db` runs it against
  `$PHARMAOS_SCHEMA_DSN`. Not wired into CI because gate-api.sh builds its own cluster and this
  check wants a _fresh_ database migrated from this tree, which is a different database from the one
  the suite runs against; wiring it means adding a migrate-then-compare step to gate-api.sh after
  its `initdb`, and that step has never been run once, so it would land as an unproven gate.
  Done means: gate-api.sh creates a second empty database, migrates it, runs this check against it,
  and the gate is proved red by dropping one column from a migration.

- **check-arabic-search.sh** - needs the database the installer built, with `pharmaos_search_key`.
  It runs inside gate-api.sh against `$TEST_DATABASE_URL --layers`, so it is wired; it is not in
  this list for wiring, it is here because a source checkout cannot run it and a reader should not
  conclude it is unmeasured.

- **check-xfail-reaches-assertion.py** - runs the suite with `--runxfail`, so it needs the API's
  dependencies, a database and the whole test tree. gate-api.sh runs it with a time budget and a
  `--self-test` first. Nothing to wire; the cost is a second pass over the tests and it is already
  paid inside the 34-minute gate.

- **check-money-rounding.py** - a static scan of the API source; it runs in gate-api.sh and in
  pre-push.sh, and it fails on this box only because it parses the tree with Python 3.10 and the API
  source uses PEP 695 generics (3.12). It could join the CI lint job beside the other Python guards;
  not done on 30 Dec because the lint job's Python is 3.12 and this file was not run there even once,
  and a gate added without one run is a gate whose first run is its proof.

- **check-line-elements.mjs** - reads the rendered cart line from the LIVE app at 390 and 1440 and
  takes an access token and a CSRF token on the command line. A gate that needs a credential is not
  a gate until the harness can mint its own session. Declared manual in check-gate-manifest with
  that reason; may not be deleted (set D shipped a cart line with no name, no remove control and no
  flags, and no assertion noticed). Done means: the harness mints a session for a seeded cashier and
  the gate takes `--port` only.

- **check-live-region.mjs** - reads every rendered role=status / role=alert / aria-live region at
  paint; needs the harness bundle (`HARNESS_BUILD_ONLY=1 node harness/render.mjs` writes it) and a
  browser. It could be a step of `check:all` beside check:contrast-rendered, which has the same
  needs; not done because the bundle and the browser are not in this box, so its first run would be
  its proof. Declared manual in check-gate-manifest with that reason.

- **check-real-route.mjs** - serves a real route from `next start` on a clean build against a real
  database; a harness frame mounts a page with fixtures, and the whole point is to see the page the
  build serves. Declared manual; needs a built app, a database and a port.

- **check-settings-scope.mjs** - logs in as six seeded role accounts against a live stack on
  http://127.0.0.1:3100 and asserts which sections each role sees. Needs the stack and six
  credentials the runner cannot mint. Declared manual; may not be deleted (the settings/permission
  boundary it asserts is not something a screenshot can assert).

## The orphan number is 2, and the method that produced it

Measured on d9275313 by walking reachability from the 18 workflow and pre-push entry points, with
workflow and shell comments stripped (a mention in a comment is not an invocation) and backslashes
normalised: `installer-windows.yml` runs `powershell -File installer\build-installer.ps1`, and a
matcher that drops Windows paths reports every script reached that way as an orphan. Of 180
check-named files, 174 are invoked. The six that are not: three pytest files the suite runs, one
capture copy under evidence/, and TWO gate scripts - `tools/design-rules/check-register.mjs` (the
Arabic register, which nothing else in the tree covers) and `tools/design-rounds/page-rig.mjs` (a
manual rig that was only ever named like a gate - it was called `rigcheck.mjs` until it was renamed on
30 Dec 2026, which is the whole point of the entry).

So the number is 2, not the 22 the first inventory reported. That scan searched names instead of
following callers, and it treated an indirection as a leaf three different ways: a step of
`check:all`, a spawn from `apps/api/scripts/gate-api.sh`, and a Windows path inside a workflow.

Both are closed in the same push, and neither by deletion. The Arabic register check is
`check:arabic-register`, a step of `check:all`, with its ratchet at the 30 sentences the tree
carries after 54 were rewritten from Egyptian colloquial to MSA. The rig is
`tools/design-rounds/page-rig.mjs`, renamed so it stops reading as a gate and not wired to anything.
The count of orphan gate scripts is 0.
