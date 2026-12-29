# Baseline: the gates on 2cc4cc87 (working document, not committed)

Assembled 2026-12-29 21:58 UTC from runs that already exist. Nothing here was measured for this document, and nothing was pushed to produce it.

## A correction to the programme's premise, before anything else

The competitive-study programme was written on 24 Dec 2026 against a `feat/design` branch that does not exist in this repository. The baseline is therefore **`main` at `2cc4cc87595786a585ddbf8f4be14fa45556ac5c` in `zizoahmed50615-afk/pharmaos`**, and every later phase works from `plan-execution`, which was cut from `main`. A phase that goes looking for `feat/design` will find nothing; read this line instead.

## The four runs this baseline is built from

| workflow | run | sha | conclusion |
|---|---|---|---|
| CI | 52608464550 | 2cc4cc87 | success |
| Queue check | 52608464601 | 2cc4cc87 | success |
| Design and quality gates | 52608464688 | 2cc4cc87 | success |
| API gate (container) | 52608462834 | 2cc4cc87 | success, certified on `api-gate-record` as `gate-verdicts/2cc4cc87595786a585ddbf8f4be14fa45556ac5c.green.txt` |

## Every step, with its own verdict

### CI - run 52608464550: 4 job(s), 52 step(s)

**Python lint ratchet (ruff 0.15.21)** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout@v5 | success |
| 3 | Run actions/setup-python@v6 | success |
| 4 | Python lint ratchet (ruff) | success |
| 5 | The API's typing ratchet (check:api-types) | success |
| 9 | Post Run actions/setup-python@v6 | success |
| 10 | Post Run actions/checkout@v5 | success |
| 11 | Complete job | success |

**JS — format / lint / typecheck / build / i18n / tests** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout@v5 | success |
| 3 | The release ref the trust-set gate reads, fetched by name | success |
| 4 | Run pnpm/action-setup@v4 | success |
| 5 | Run actions/setup-node@v4 | success |
| 6 | Run pnpm install --frozen-lockfile | success |
| 7 | Run pnpm format:check | success |
| 8 | Run pnpm lint | success |
| 9 | Run pnpm typecheck | success |
| 10 | Run pnpm build | success |
| 11 | Run pnpm check:i18n | success |
| 12 | Design gates (ratcheted; the counts are the backlog, not the rule) | success |
| 13 | The secret scanner proves it can fail | success |
| 14 | The gates the register does not run (no browser, no database, no font) | success |
| 15 | PowerShell parses (every tracked .ps1) | success |
| 16 | Render the harness bundle the rendered gates measure | success |
| 17 | Run pnpm test (UTC, the pharmacy's clock, and one ahead of it) | success |
| 18 | The Arabic font the app declares (so label widths are measured in it) | success |
| 19 | Icon side check (leading icons render on the inline start) | success |
| 20 | Receipt print gate (one unit and two decimals on every printed sheet) | success |
| 38 | Post Run actions/setup-node@v4 | success |
| 39 | Post Run pnpm/action-setup@v4 | success |
| 40 | Post Run actions/checkout@v5 | success |
| 41 | Complete job | success |

**Wheel · SBOM · OSV** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout@v5 | success |
| 3 | Run actions/setup-python@v6 | success |
| 4 | Python build tooling | success |
| 5 | Artifact gates (wheel contents, SBOM drift, OSV) | success |
| 6 | Keep the SBOM on the runner's disk (artifact upload suspended) | success |
| 11 | Post Run actions/setup-python@v6 | success |
| 12 | Post Run actions/checkout@v5 | success |
| 13 | Complete job | success |

**Migrations up/down/re-up · seed freshness · double apply** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout@v5 | success |
| 3 | Run actions/setup-python@v6 | success |
| 4 | PostgreSQL 17 binaries | success |
| 5 | Python deps the model/migration comparison imports | success |
| 6 | Licence activation on a fresh database, on a port nothing else uses | success |
| 7 | Models match migrations (the JS job cannot run this - it needs Python) | success |
| 8 | Migration gates (up/down/re-up, seed freshness, double apply) | success |
| 15 | Post Run actions/setup-python@v6 | success |
| 16 | Post Run actions/checkout@v5 | success |
| 17 | Complete job | success |

### Queue check - run 52608464601: 1 job(s), 15 step(s)

**Lint and the database-free tests** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout@v5 | success |
| 3 | Free space on the runner | success |
| 4 | Run actions/setup-python@v5 | success |
| 5 | Install what the checks need | success |
| 6 | ruff F821, undefined names block a pull request | success |
| 7 | ruff, the ratchet ci.yml runs | success |
| 8 | The manifest and the tree name the same test files | success |
| 9 | black, the pinned formatter over the API | success |
| 10 | black, the catalogue build toolchain | success |
| 11 | pytest without a database | success |
| 12 | pytest for the licence CLI | success |
| 23 | Post Run actions/setup-python@v5 | success |
| 24 | Post Run actions/checkout@v5 | success |
| 25 | Complete job | success |

### Design and quality gates - run 52608464688: 9 job(s), 122 step(s)

**Is this run still the tip?** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Compare this run's sha with the branch tip | success |
| 3 | Complete job | success |

**Contrast stability (the record the register reads) / Five sweeps, one verdict, recorded** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout@v5 | success |
| 3 | Run pnpm/action-setup@v4 | success |
| 4 | Run actions/setup-node@v4 | success |
| 5 | Run pnpm install --frozen-lockfile | success |
| 6 | Render the harness bundle the sweep measures | success |
| 7 | Five sweeps, one recorded verdict | success |
| 8 | Write the verdict to the ref the register reads | success |
| 9 | Fail on a verdict that is not green | success |
| 16 | Post Run actions/setup-node@v4 | success |
| 17 | Post Run pnpm/action-setup@v4 | success |
| 18 | Post Run actions/checkout@v5 | success |
| 19 | Complete job | success |

**The fourteen rendered gates that nothing invoked — their own job, not a quarter** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Is this run still relevant? | success |
| 3 | The Arabic face the product ships | success |
| 4 | Run actions/checkout@v5 | success |
| 5 | The release ref the trust-set gate reads, fetched by name | success |
| 6 | Run pnpm/action-setup@v4 | success |
| 7 | Run actions/setup-node@v4 | success |
| 8 | Run pnpm install --frozen-lockfile | success |
| 9 | Run actions/setup-python@v6 | success |
| 10 | The interpreter that can import the API, for the contract row | success |
| 11 | Render the harness bundle the rendered gates measure | success |
| 12 | The fourteen rendered gates that nothing invoked | success |
| 21 | Post Run actions/setup-python@v6 | success |
| 22 | Post Run actions/setup-node@v4 | success |
| 23 | Post Run pnpm/action-setup@v4 | success |
| 24 | Post Run actions/checkout@v5 | success |
| 25 | Complete job | success |

**The register, quarter a — its own rows, its own line** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Is this run still relevant? | success |
| 3 | The Arabic face the product ships | success |
| 4 | Run actions/checkout@v5 | success |
| 5 | The release ref the trust-set gate reads, fetched by name | success |
| 6 | Run pnpm/action-setup@v4 | success |
| 7 | Run actions/setup-node@v4 | success |
| 8 | Run pnpm install --frozen-lockfile | success |
| 9 | Run actions/setup-python@v6 | success |
| 10 | The interpreter that can import the API, for the contract row | success |
| 11 | Render the harness bundle the rendered gates measure | success |
| 12 | check:register — quarter a, with its progress file | success |
| 13 | Hand the record to the aggregates job | success |
| 23 | Post Run actions/setup-python@v6 | success |
| 24 | Post Run actions/setup-node@v4 | success |
| 25 | Post Run pnpm/action-setup@v4 | success |
| 26 | Post Run actions/checkout@v5 | success |
| 27 | Complete job | success |

**The register, quarter b — its own rows, its own line** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Is this run still relevant? | success |
| 3 | The Arabic face the product ships | success |
| 4 | Run actions/checkout@v5 | success |
| 5 | The release ref the trust-set gate reads, fetched by name | success |
| 6 | Run pnpm/action-setup@v4 | success |
| 7 | Run actions/setup-node@v4 | success |
| 8 | Run pnpm install --frozen-lockfile | success |
| 9 | Run actions/setup-python@v6 | success |
| 10 | The interpreter that can import the API, for the contract row | success |
| 11 | Render the harness bundle the rendered gates measure | success |
| 12 | check:register — quarter b, with its progress file | success |
| 13 | Hand the record to the aggregates job | success |
| 23 | Post Run actions/setup-python@v6 | success |
| 24 | Post Run actions/setup-node@v4 | success |
| 25 | Post Run pnpm/action-setup@v4 | success |
| 26 | Post Run actions/checkout@v5 | success |
| 27 | Complete job | success |

**The register, quarter d — its own rows, its own line** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Is this run still relevant? | success |
| 3 | The Arabic face the product ships | success |
| 4 | Run actions/checkout@v5 | success |
| 5 | The release ref the trust-set gate reads, fetched by name | success |
| 6 | Run pnpm/action-setup@v4 | success |
| 7 | Run actions/setup-node@v4 | success |
| 8 | Run pnpm install --frozen-lockfile | success |
| 9 | Run actions/setup-python@v6 | success |
| 10 | The interpreter that can import the API, for the contract row | success |
| 11 | Render the harness bundle the rendered gates measure | success |
| 12 | check:register — quarter d, with its progress file | success |
| 13 | Hand the record to the aggregates job | success |
| 23 | Post Run actions/setup-python@v6 | success |
| 24 | Post Run actions/setup-node@v4 | success |
| 25 | Post Run pnpm/action-setup@v4 | success |
| 26 | Post Run actions/checkout@v5 | success |
| 27 | Complete job | success |

**The register, quarter c — its own rows, its own line** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Is this run still relevant? | success |
| 3 | The Arabic face the product ships | success |
| 4 | Run actions/checkout@v5 | success |
| 5 | The release ref the trust-set gate reads, fetched by name | success |
| 6 | Run pnpm/action-setup@v4 | success |
| 7 | Run actions/setup-node@v4 | success |
| 8 | Run pnpm install --frozen-lockfile | success |
| 9 | Run actions/setup-python@v6 | success |
| 10 | The interpreter that can import the API, for the contract row | success |
| 11 | Render the harness bundle the rendered gates measure | success |
| 12 | check:register — quarter c, with its progress file | success |
| 13 | Hand the record to the aggregates job | success |
| 23 | Post Run actions/setup-python@v6 | success |
| 24 | Post Run actions/setup-node@v4 | success |
| 25 | Post Run pnpm/action-setup@v4 | success |
| 26 | Post Run actions/checkout@v5 | success |
| 27 | Complete job | success |

**The register's aggregates — do the four quarters union to the declared list** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Is this run still relevant? | success |
| 3 | Run actions/checkout@v5 | success |
| 4 | Run pnpm/action-setup@v4 | success |
| 5 | Run actions/setup-node@v4 | success |
| 6 | Run pnpm install --frozen-lockfile | success |
| 7 | Collect the four quarters | success |
| 8 | Prove the union, then write the one record the population gate reads | success |
| 9 | check:populations — every declared sentence, read from the merged record | success |
| 16 | Post Run actions/setup-node@v4 | success |
| 17 | Post Run pnpm/action-setup@v4 | success |
| 18 | Post Run actions/checkout@v5 | success |
| 19 | Complete job | success |

**One sentence - did this run measure the tip, and what did the register say** - success

| # | step | verdict |
|---|---|---|
| 1 | Set up job | success |
| 2 | Collect the quarters' own records | success |
| 3 | Say what this run measured, or say that it measured nothing | success |
| 4 | Complete job | success |

## The register: 76 steps and four words

The run's own closing sentence: **"the register measured 2cc4cc87595786a585ddbf8f4be14fa45556ac5c and reported 72 green, 0 failed, 1 not measured, 3 not applicable, over 76 step(s) from 4 quarter record(s)."**

| quarter | rows | ran | green | failed | not measured | not measurable in ci | not applicable | excluded as aggregates | population sentences |
|---|---|---|---|---|---|---|---|---|---|
| a | 1-20 of 77 declared | 20 | 19 | 0 | 0 | 1 | 0 | 0 | 4 of 22 declared row(s) in this chain emitted |
| b | 21-40 of 77 declared | 19 | 19 | 0 | 0 | 0 | 0 | 1 | 1 of 22 declared row(s) in this chain emitted |
| c | 41-60 of 77 declared | 20 | 20 | 0 | 0 | 0 | 0 | 0 | 9 of 22 declared row(s) in this chain emitted |
| d | 61-77 of 77 declared | 17 | 14 | 0 | 0 | 0 | 3 | 0 | 8 of 22 declared row(s) in this chain emitted |

### The population rule, applied to this baseline

The programme's rule since 24 Dec: a green that judged less than it claimed is a number that does not exist. The register counts population sentences itself, and on this run it reports that most rows did not state the population they judged: 4 of 22 in quarter a, 1 of 22 in quarter b, 9 of 22 in quarter c, 8 of 22 in quarter d.

- Quarter a, rows that emitted no population sentence: check:nested-interactive, check:icons, check:frame-pairs, check:pack-provenance, check:pack-verifier, check:rawkeys, check:contrast-rendered, check:target-size, check:migration-immutability, check:painted, check:fixture-subjects, check:x-scroll, check:below-fold, check:leading, check:contrast, check:manifest, check:token-params, check:token-params-proves - check:populations is the gate that judges this, not this line
- Quarter b, rows that emitted no population sentence: check:nested-interactive, check:dynamic-keys, check:state-pages, check:icons, check:frame-pairs, check:pack-provenance, check:pack-verifier, check:rawkeys, check:contrast-rendered, check:target-size, check:migration-immutability, check:painted, check:fixture-subjects, check:x-scroll, check:below-fold, check:design, check:leading, check:contrast, check:text-guards, check:token-params, check:token-params-proves - check:populations is the gate that judges this, not this line
- Quarter c, rows that emitted no population sentence: check:dynamic-keys, check:state-pages, check:frame-pairs, check:pack-provenance, check:pack-verifier, check:rawkeys, check:contrast-rendered, check:target-size, check:migration-immutability, check:below-fold, check:design, check:manifest, check:text-guards - check:populations is the gate that judges this, not this line
- Quarter d, rows that emitted no population sentence: check:nested-interactive, check:dynamic-keys, check:state-pages, check:icons, check:painted, check:fixture-subjects, check:x-scroll, check:design, check:leading, check:contrast, check:manifest, check:text-guards, check:token-params, check:token-params-proves - check:populations is the gate that judges this, not this line

A row without a population sentence is still a green the register accepted - the gate ran and exited 0 - but this baseline records that its population is **not stated by the run**, and a later phase comparing against it should compare the verdict rather than a number.

### Every NOT RUN and NOT APPLICABLE row, named with its reason

- Quarter d: NOT APPLICABLE  "check:frame-pairs" exited 69 after 102ms - NOT APPLICABLE  no frame on disk in /downloads/runs/latest - this machine has no run to compare; call it where frames exist, or pass --shoot
- Quarter d: NOT APPLICABLE  "check:pack-provenance" exited 69 after 94ms - NOT APPLICABLE  no .pack.json under /downloads/runs/latest - this machine is not where it runs; call it where packs exist
- Quarter d: NOT APPLICABLE  "check:pack-verifier" exited 69 after 265ms - NOT APPLICABLE  no pack found: no manifest.json under /downloads/runs and no --pack named, so "every pack is checkable" would mean nothing.
- Quarter a: the register counts **1 row as "not measurable in ci"** and does not name it in the quarter log. The row it refers to is the authenticated arm, and the run states its reason in full: "NOT RUN (the authenticated arm needs no API named (PHARMAOS_SERVE_API_URL) and no signing key named (PHARMAOS_SERVE_LICENSE_KEY), so no logged-in page can be served here; the login arm above still measured, and it measures less than the whole class)". A baseline that dropped this row would claim a class of pages was measured when only its anonymous half was.
- Quarter d: NOT RUN, named by the run: **check:build-id**, because there is no `.next/BUILD_ID` in a tree that never runs a Next build. See the reds section below for why that is by design rather than a gap.

## Reds outside the four workflows, as facts

- **Till gateway, run 52608464456** (fired by the same push to main): red at **TG.5**, `actual=missing (switch value: absent)`. The silent installer exits 0 having written the config and never starts the API, so nothing writes the LAN switch's mirror on a fresh device. Three layers: the feature is off by configuration, the installer does not start the app, and nothing in the product issues a certificate for the enabled path. Not one of the owner's four, and not fixed.
- **check:build-id**: NOT RUN on every run, by design. There is no `.next/BUILD_ID` in the tree the register measures - that job renders the harness bundle and never runs a Next build - so the gate exits 78 and the loop prints NOT RUN rather than counting it as a failure or a pass.

## Two instrument facts that change how these rows are read

1. **The contrast sweep measures five times.** `check:contrast-rendered.mjs --repeat 5` runs the sweep five times on one bundle and compares the failing sets. A row that cannot attach to a browser is now **NOT MEASURED** rather than a failing row, and any unmeasured row makes the sweep exit 78 naming it instead of manufacturing an UNSTABLE verdict. On this run all five sweeps measured: 36 page-state-width rows, 4011 text nodes, 0 failing rows in each.
2. **capture-mode's negative control fires.** "PASS: no safe case moved the page, and the old mode was seen moving it; D measured 2, not measured 0" - the gate proves it can still see the hazard, not only that the safe cases were quiet. A cold runner occasionally cannot attach to chrome within its patience; the gate now retries once on a fresh port and, if it still cannot, exits 78 rather than reporting a red about a page it never saw.

## How to read this

Every verdict above is quoted from a run on `2cc4cc87` with its run id. Where this document states a count it is the run's own sentence; where it states a population it is the sentence the run printed; where the run printed none, the row says so. Nothing here was inferred from the code.
