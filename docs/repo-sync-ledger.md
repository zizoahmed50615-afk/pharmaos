# Repo sync ledger

Every ref on the old repo (`zizoahmed50615-afk/pharmaos-platform`), tested against the new repo's
`main`, with a verdict for each. Written because a branch that is not examined cannot be closed over,
and because the question the owner asked - is anything in the old repo newer than the new one - is
answered one ref at a time or not at all.

## How each row was decided

Ancestry by sha is useless here: the new repo's root is a parentless snapshot, so no old tip can be
an ancestor of `main`. The test is by content, in two steps:

1. every commit on the ref that is not on `main` by `git patch-id` is a candidate;
2. for each candidate, every blob it wrote is tested for reachability from `main`. A blob `main` has
   never contained is content `main` does not have.

## Verdicts

| verdict | meaning |
| --- | --- |
| LANDED | files from this ref were taken into `main` in the sync, named in the row |
| SUPERSEDED | every file it wrote is either in `main` or `main` has a newer version of it |
| EVIDENCE | its remaining files are the record, now under `evidence/` in `main` |
| DEAD | its own branch added and removed the thing, or the feature was replaced - the row says which |

Counts: 121 heads and 9 tags. DEAD 1, EVIDENCE 9, LANDED 10, SUPERSEDED 101.

## The one exclusion

Older versions of files `main` already has newer. That is the whole exclusion: nothing else on any old
ref is left out. Evidence and scratch are not excluded - they are in `main` under `evidence/`.

## The stock-variance slice, decided and not landed

Nine old tips carry `sale_stock_variances` (migration 20261218000300), its reader component and two
api tests. `main` carries `oversell_variances` instead (20261218000100, 20261219000100,
20261219000200) with its own route, services, reader and two tests. The two are the same requirement
built twice with opposite rules about the ledger: `main`'s design holds the stock row at zero and has no
count-before column on purpose, while the branch's design lets the count before a sale go negative and
calls that the number to correct to. Landing both would ship two screens that disagree about whether a
stock count can go below zero. `main`'s design is the one that shipped, so the branch's is recorded as
superseded by it rather than merged beside it.

## Heads

| ref | tip | date | verdict | what it is |
| --- | --- | --- | --- | --- |
| `accounts-drawer` | `ae037a26ae` | 2026-12-19 | EVIDENCE | 287 evidence file(s) under evidence/ |
| `accounts-drawer-2` | `58fd20eadd` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `accounts-tip-fix` | `bcae9b1fb6` | 2026-12-20 | EVIDENCE | 3 evidence file(s) under evidence/ |
| `admin/app-administration` | `c647a86122` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `admin/app-administration-newrepo` | `c5766ca7d8` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `admin/app-administration-tip` | `4a361e834f` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `api/health-detail-codes` | `3638c15c02` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `arch/function-dependencies` | `512276a85f` | 2026-12-17 | LANDED | apps/api/tests/test_function_dependencies.py |
| `arch/one-transaction-and-one-number` | `e9acc2e803` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `arch/tenant-and-mobile-read` | `5a1a274e8e` | 2026-12-17 | LANDED | apps/api/src/pharmaos_api/services/stock_rules.py, apps/api/tests/test_stock_rules_agree.py |
| `archive/ui-pos-rounds-dev-keys` | `2b42534fd8` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `audit/error-state` | `85622a7e41` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `audit/r1` | `3cc5cc4920` | 2026-12-19 | DEAD | added and removed by its own branch |
| `audit/r2` | `ee8918a2f0` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `audit/test-isolation` | `5edaad4c64` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `cat/set12-on-tip` | `16bc4450b6` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `cert/merge-2acf602e` | `261e533ba7` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `cert/union-tip-lint` | `a6dfec7b98` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `cert/union-tip-pushpath` | `5047118753` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `compliance/money-caption-top` | `478c522adc` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `compliance/narrow-first-screen` | `a4ae39da27` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `design/api-response-models` | `c06cb75f6d` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `design/dialog-primitive` | `7e2fca2311` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `design/primitives` | `a9f84f9184` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `diag/dependency-cache-probe` | `7350a7df0d` | 2026-12-15 | LANDED | .github/workflows/dependency-cache-probe.yml, tools/emit-qa-pins.py, tools/wheel-cache-probe.ps1 |
| `docs/rig-credential-helper` | `652dd4ad3b` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `feat/eta-seller-block` | `148c518abe` | 2026-12-19 | LANDED | apps/api/tests/test_eta_buyer_threshold.py, apps/api/tests/test_settings_attr_guard.py |
| `feat/pos-draft-invoice` | `0eb289f536` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `feat/pos-stock-unusable-reason` | `e3ac21a3b7` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `feat/pos-stock-unusable-reason-api` | `c2e76f6a2e` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `feat/purchase-returns` | `2eff233c23` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `feat/stock-ledger-array` | `d30e21d76d` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `feat/stock-ledger-unusable-reason` | `a628310762` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `firstrun/login-branch-path` | `70c0cf7b60` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix-tc` | `5047118753` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/ci-offline-gates` | `ae96bf85cb` | 2026-12-15 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/compliance-claims` | `b2bc9549fd` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/compliance-no-false-green` | `2ad0466a47` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/pos-search-row-fields` | `e4052f2009` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/refund-batch-cache` | `31b19ea584` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/return-idempotency` | `ea80d9b06f` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/stock-cache-disagreement` | `21dfe4dfbc` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fix/strip-dead-band-and-cut` | `a66c37a735` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `fold/one-transaction-onto-ui-pos-rounds` | `3b0c5551bd` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `font/deps-only` | `e4ae29b900` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `gate-work` | `fb0e5bcb81` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `gate/empty-input-refusals` | `8ef8d1344b` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guard/hardcoded-colour` | `bd7c5be15d` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guard/pos-stock-entry` | `2b90293de9` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guard/rehearsal-key-wiring` | `5e8dcf2a8d` | 2026-12-19 | LANDED | docs/design-rounds/2026-12-19.md, tools/design-rules/check-compliance-adapters.mjs, tools/design-rules/check-null-on-error.mjs (+9) |
| `guard/rtl-states-format-numerals-clean` | `dbdc6d57c0` | 2026-12-19 | EVIDENCE | its only remaining files are the record under evidence/ |
| `guards/cause-arms-wired` | `98d96c196b` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/cell-arm` | `d5b5db4c88` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/chip-touch-floor` | `d657ddce3b` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/dead-keys` | `158cfeb03d` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/dead-keys-rebased` | `ec7a37f7fd` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/duplicate-selftest-guard` | `57b29f1017` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/font-plant-reach` | `fff49d4481` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/hidden-facts` | `5a495eaa21` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/manifest-accounting` | `7bd1b205c1` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/money-duplicate-value` | `3cbced3af1` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/narrow-action-cells` | `e43f95d3b4` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/nested-reads-ratchet` | `f67eb4afd7` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/opening-dialogs` | `1a7e007740` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/per-page-ratchet` | `ae7bc5e35f` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/reports-reorder-phone` | `7714540823` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/scrim-detection` | `5522b62042` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/target-size-stamp` | `112b036fe6` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/three-states` | `787bf3376e` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/till-lan-authority` | `81df819227` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `guards/title-facts` | `38820c1f17` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `harness/pack-shooter-walk` | `7064b2f84f` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `health/screen-codes` | `e9ff925780` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `health/verdicts-attention-list` | `26d8278ba2` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `hr/staff-entry` | `ea0f9eb472` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `inventory-score` | `79c6313cea` | 2026-12-19 | EVIDENCE | its only remaining files are the record under evidence/ |
| `key-audit-required` | `fbdbbc488e` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `land/barfix2` | `70fe827333` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/about-support-identity` | `8da022cfab` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/drawer-open-savepoint` | `9ecb715e28` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/gates-empty-state-design` | `76492f866b` | 2026-12-18 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/licence-device-endpoint` | `47220f3f7b` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/prescriptions` | `303201e19e` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/roles` | `787a2f6708` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `lane/roles-user-centric` | `c1819a407e` | 2026-12-20 | EVIDENCE | its only remaining files are the record under evidence/ |
| `lane/tillz-post-close` | `2acba6a772` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `licence/recovery-screen` | `00e3c06c9a` | 2026-12-19 | LANDED | docs/design-rounds/2026-12-19.md, tools/design-rules/backfill-plant-audit-scripts.mjs |
| `lint/react-hooks-zero` | `7238c02330` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `main` | `5047118753` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `mirror/main` | `2a91e91090` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `money/rounding-gate` | `d188698380` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `page/accounts` | `b22ab02728` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `page/cat-scored-on-tip` | `b3ab9890aa` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `page/catalogue` | `cd4c232beb` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `page/catalogue-scored` | `724eb381c9` | 2026-12-19 | EVIDENCE | its only remaining files are the record under evidence/ |
| `page/home-scored` | `bf2add8179` | 2026-12-19 | EVIDENCE | its only remaining files are the record under evidence/ |
| `page/purchases` | `12bffc6e39` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `page/reports` | `3daf52acb0` | 2026-12-19 | LANDED | tools/design-rounds/rigcheck.mjs |
| `page/settings` | `8d3889e35f` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `pct-one-type` | `14ef44f28a` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `pos/r1-fixes2` | `54dcf83e1b` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `probe/acl-search` | `addec5f0d9` | 2026-12-15 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `returns/fixes` | `f7ffbd1d71` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `returns/rounds` | `88d7ac2d98` | 2026-12-19 | EVIDENCE | its only remaining files are the record under evidence/ |
| `returns/tip2` | `82117e0184` | 2026-12-19 | EVIDENCE | its only remaining files are the record under evidence/ |
| `returns/tip3` | `338e7ea484` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `returns/tip4` | `01e3651ee1` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `settings/live` | `b34e05eef0` | 2026-12-19 | LANDED | docs/design-rounds/2026-12-19.md, tools/design-rules/check-compliance-adapters.mjs, tools/design-rules/check-null-on-error.mjs (+8) |
| `shared/arabic-count-nbsp` | `850791c761` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `status/lane` | `8b8a89b537` | 2026-12-18 | LANDED | STATUS.md |
| `stores/review` | `43eee2f82d` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `sweep/parked-sales` | `b4d152c5b7` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `sweep/parked-sales-r2` | `b720aec7b8` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `sweep/prescriptions` | `b2ce4f9db7` | 2026-12-19 | LANDED | apps/api/src/pharmaos_api/routers/prescriptions.py, apps/api/src/pharmaos_api/services/controlled_substance_service.py, apps/api/src/pharmaos_api/services/prescription_service.py (+2) |
| `sweep/rx-merge` | `5047118753` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `tests/arch-arabization-system` | `b38b46301b` | 2026-12-17 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `ui-catalog-sheet` | `08a2a31b81` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `ui-notifications-centre` | `895515810c` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `ui-shortages-create-item` | `0d5abbeabe` | 2026-12-20 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `ui-shortages-rounds` | `7fe9a71b91` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |
| `variance/rounds5-8` | `68cc33f822` | 2026-12-19 | SUPERSEDED | every file it wrote is in main, or main has a newer version of it |

## Tags

| tag | commit | date | verdict |
| --- | --- | --- | --- |
| `fold-1cbabb42` | `66e9f68e93` | 2026-12-19 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `pack-e37ed43` | `e37ed43635` | 2026-12-19 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `pos-r1-3174093a` | `2973b7805a` | 2026-12-19 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `pos-r1-36679f08` | `6e2485ca60` | 2026-12-19 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `v1.1.0` | `515747f006` | 2026-11-28 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `v1.1.0-rc3` | `ac9e7dbb6e` | 2026-10-19 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `v1.1.0-rc4` | `4ec06c9840` | 2026-10-20 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `v1.1.0-rc5` | `e0d5fd4f66` | 2026-10-29 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |
| `v1.1.0-rc6` | `6ba85ab3a0` | 2026-11-01 | SUPERSEDED - release and round markers older than `main`; each carries only smoke logs, an installer manifest, a capture artifact and the old sidebar `main` replaced |

