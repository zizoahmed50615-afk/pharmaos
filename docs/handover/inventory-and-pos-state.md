# Handover: inventory screen (and the POS state this lane leaves behind)

Written 2026-12-18 20:35 by the design lane, 55 minutes before the lane expires.
Read this first, then `docs/handover/inventory-inv01-brief.md` (the frozen review brief).

## Branch and tip

- Branch: `design/primitives`, tip **9acb754**, pushed to origin, tree clean.
- Trunk for new work: `guard/rtl-states-format-numerals`. A build-ready worktree may exist at
  `/tmp/work/.trunk` with node_modules hardlinked in (hardlinks stay inside the worktree root;
  symlinks do not - that is what Turbopack refuses). It is in `.git/info/exclude`.
- Do NOT: merge/rebase/force, push to `pct-one-type`, cherry-pick `14ef44f`, touch `apps/api`,
  edit `/memory`, or touch the catalogue / reports / settings pages (other lanes own them).

## What this lane changed (oldest first, all pushed)

| commit  | what it fixed                                                                                                                                                                                    |
| ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 45c2013 | the low-stock filter is drawn only where a row has a threshold, or while it is the reason the list is filtered                                                                                   |
| aa73bdd | batch drawer stops breaking values at 390; cost columns off below sm                                                                                                                             |
| b07185c | the locked-value card names what it sums («قيمة المخزون غير القابل للبيع» + «منتهٍ + محجور + مسحوب»)                                                                                             |
| 9402898 | settings boxes stop printing three decimals                                                                                                                                                      |
| ce41cdf | drawer: sell price column so every margin has a basis; ⋯ acts at 390; footer «المتاح للبيع 61 · خارج المتاح 25 (منتهية)»; report value column names its basis + currency                         |
| 9407a41 | expiry tab's value carries its currency                                                                                                                                                          |
| 914b246 | batch state sits under its number at 390 so the row menu is reachable                                                                                                                            |
| 2eb04fe | drawer names which price is live and which is frozen: «سعر البيع عند الاستلام» / «هامش الاستلام» + live «سعر البيع الحالي» in the header; settings states the order quantity (trigger − on hand) |
| 938f65e | batch acts stay on one line (sheet widened to max-w-5xl)                                                                                                                                         |
| d4c6207 | threshold fields named by what they do: «اطلب عند» / «مخزون الأمان», hints state the act                                                                                                         |
| 34b0b3d | filter says how many rows it leaves out; batches tab states its scope; «سقف المخزون»                                                                                                             |
| 9acb754 | the filter note counts after the words, so no numeral has to agree with a noun                                                                                                                   |

Earlier in the same lane (before this handover's window): the reorder/floor resolver work,
location filters hidden where no row has a location, days-left in `Ltr`, bucket labels stating
the band, absence rules in `packages/ui/src/absence.md`.

## Rulings in force (do not re-derive)

1. **Current margin goes to a report, not the batch drawer.** At-receipt margin answers "did we
   buy well"; current margin answers "should we reprice now". Two different readers. The drawer
   keeps the frozen margin, labelled as at-receipt.
2. **A page whose data has three time-bases - live, at-receipt, as-typed - needs every label to
   say which one it shows.** (Acceptance-checklist rule, not a page rule.)
3. Floor and trigger are two different things: `reorder_point` is when you order, `min_stock_level`
   is the floor. One resolver, `LOW_STOCK_THRESHOLD_SQL` in `apps/api/.../inventory_service.py:124`,
   imported by the alert engine. Both fields stay settable. `0` means "not set" on both - a count
   of non-null rows is NOT a count of configured thresholds.
4. A control is drawn only when the dimension it acts on has a value in the data in front of it;
   a filter that cannot match comes off, and it stays drawn while it is the reason the list is
   filtered (never strand a reader inside a filter they cannot clear).
5. One control per act per state; the control may change shape with the room (⋯ at 390), never the acts.
6. The council cannot be dispatched in this deployment (`delegate-skills` not installed). Rounds are
   **judging pending**; never substitute your own verdict. A same-family blind reviewer is available
   through the parent, which is a second opinion and NOT the council - record both, side by side.

## Open items, with state

1. **Reviewer finding 5 - حجز on an expired batch: closed as an API gap, not a screen gap.**
   `writeoff_cause` does not exist in this checkout (the string appears only as a report bucket in
   `reports.py:549`); the only write-off path is `expiry_sweep` (system/CLI). No manual endpoint.
   Do not draw a control for an endpoint that does not exist. Routed to the audit lane.
2. **Reviewer finding 7 - «نفدت» as a batch status: disproved, no change made.** `depleted` is a
   real batch status with writers in the tree: `inventory_service.py:626`, `sales_service.py:806`,
   read by `return_service.py:586`, allowed by the schema CHECK. It is zero on the seeded branch
   only because nothing has sold out. Dropping the bucket would hide a real state.
3. **Reviewer finding 8 - the row overflow menu at 1440: not reproducible.** The menu is drawn only
   in the `phone` variant (`if (phone)` in `InventoryRowActions`); at ≥sm all three acts are buttons
   and there is no menu to duplicate. Its chevron is the Popover's own. Nothing to fix; check the
   frames before believing it.
4. **Reviewer finding 9 - the 390 batches card cut with no scroll cue: disproved by measurement.**
   `table scrollWidth=292 clientWidth=292; card 340/340; document 390/390` - no horizontal overflow.
   What the reviewer saw is the table continuing below the 844 viewport, which is ordinary scroll.
5. **Reviewer finding 10 - the filter's exclusion note: DONE at 34b0b3d / 9acb754.** Verified by DOM
   string at 390: `أصناف بلا حد تنبيه غير مشمولة في هذا الفلتر: 1`, two rows shown.
6. **Dark parity: NOT DONE.** Batches tab, drawer, settings dialog and row menu are captured in light
   only. Capture them in dark before claiming the matrix. The list tab is captured in both themes at
   390 and 1440 and reads clean.
7. **Quarantined state: NOT SHOWN.** Every محجورة figure is zero. Seed a quarantined batch and capture.
8. **«الحد الأقصى للمخزون» → «سقف المخزون»: DONE at 34b0b3d, verified in the rendered page.** The
   settings dialog's field labels now read, in order: «اطلب عند | مخزون الأمان | سقف المخزون | الرف»
   (DOM read from the rendered dialog at 390, commit b4cf883's tree, build disk=hfr54c7tQb_AZLeBgTKAu).
9. **«بل مكان» question: answered, no defect.** The string on the row is «بلا مكان» = "no location"
   (`inventory.no_location`), correct for rows whose shelf is empty - which is also why the shelf and
   zone filters are hidden on this branch. It was misread at small size; the string settles it.

## Build and capture from this box

Stack (postgres + API + web) after a sandbox restart:

```sh
bash /tmp/real-stack.sh          # starts pg, runs migrations, starts the API on 8000, activates the licence, logs in, starts web on 3100
# if login comes back 401, log in by hand and re-write /tmp/login.json:
source /tmp/real-env.sh
curl -s -o /tmp/login.json -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"$PHARMAOS_ADMIN_USER\",\"password\":\"$PHARMAOS_ADMIN_PASSWORD\"}"
```

Build and shoot (one screen state per run; each run overwrites the same filenames, so copy them out):

```sh
cd /tmp/work/apps/web && PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next build
cd /tmp/work && REAL_JS="$(cat /tmp/drive_batches.js)" timeout 110 bash /tmp/real-shoot.sh \
  "/inventory" "390x844:phone,1440x1000:desktop"
```

Drive scripts that exist and work: `/tmp/drive_batches.js` (opens the batch drawer),
`/tmp/drive_settings_dialog.js` (row settings), `/tmp/drive_row_menu.js` (row ⋯ at 390),
`/tmp/drive_report_tab.js` (batches tab), `/tmp/drive_low_filter.js` (low-stock filter on),
`/tmp/drive_report_measure.js` (table overflow measurement).
NEVER put `||` in a drive script: the harness splits REAL_JS on it and refuses the expression.

Seeds: `apps/web/harness/fixtures/seed_reorder_thresholds.py` with modes `split` / `both` / `clear`
sets the four threshold cases (trigger only, floor only, neither, both). The branch currently has the
`both` seed applied (one row reorder 100 + min 10, one row min 2000), which is why two rows read low.
Teardown: `... seed_reorder_thresholds.py clear`.

Every frame must name commit, port 3100, serverPid and `build: disk=<id> served=<id>`. A frame with
`commit: null` and `h1: تسجيل الدخول` means a dead session, not a page.

## Rebuilding the stack after a sandbox reset (2026-12-18 21:38, verified)

The reset took the venv, the pgserver data dir, the vendor key, the licence file and node_modules
with it. This is the sequence that brought it back, in order, each step verified by its own output.

1. **Venv and deps.** `uv venv /tmp/api-venv --python 3.12`; `uv pip install --python
/tmp/api-venv/bin/python -e apps/api pgserver`; then `-e tools/license-cli`. Node deps:
   `pnpm install --frozen-lockfile` at the repo root (18s).
2. **Postgres 16.2 without root.** The box has the PostgreSQL _client_ only. `pgserver` ships a
   full server binary. Data dir `/home/sandbox/pharmaos-rehearsal/pgdata`.
3. **The three extensions, compiled from the PG 16.2 source** (`/tmp/postgresql-16.2`) against
   pgserver's own `pg_config` (`<venv>/lib/python3.12/site-packages/pgserver/pginstall/bin/pg_config`):
   `pg_trgm`, `fuzzystrmatch`, `pgcrypto`. pgcrypto is the one that fights: it needs OpenSSL
   headers this box does not have (Node vendors them at `/usr/include/node`), and those headers
   map `EVP_MD_CTX_size` to `EVP_MD_CTX_get_size_ex`, which the system OpenSSL 3.0.2 does not
   export. Two lines of C in `/tmp/shim.c` define it via `EVP_MD_CTX_get0_md` + `EVP_MD_get_size`;
   build with `PG_CPPFLAGS="-I/usr/include/node -DUSE_OPENSSL"` and
   `SHLIB_LINK="/tmp/shim.o /usr/lib/x86_64-linux-gnu/libcrypto.so.3"`, then `make install`.
4. **TCP on 5433.** The API defaults to `127.0.0.1:5433` and builds its URL from host:port, so a
   unix socket will not do. Append `host all all 127.0.0.1/32 trust` to `pgdata/pg_hba.conf`,
   `pg_ctl -D pgdata stop -m fast`, then start
   `postgres -D pgdata -p 5433 -k /tmp -c listen_addresses=127.0.0.1` under `setsid` so it
   outlives the bash call.
5. **Schema and data.** `DATABASE_URL=postgresql://postgres:@127.0.0.1:5433/pharmaos python
tools/apply-migrations.py --database-url "$DATABASE_URL" --repo-root .` → 137 applied.
   `bootstrap-branch --name "صيدلية النور"`, `PHARMAOS_ADMIN_PASSWORD=... bootstrap-admin
--username admin --full-name "مدير النظام"`, `skeleton-demo-data` (barcode 6224000000017).
6. **A licence the API actually trusts, without the rehearsal kid.** The vendor key lives in the
   vault: `tools vault write-file --key password --name "PharmaOS vendor licence signing key (kid
2b5c2c97)"` returns a base64 blob → decode to `~/.pharmaos-vendor/license-signing.key` (0600);
   the passphrase entry of the same kid goes into `PHARMAOS_LICENSE_PASSPHRASE`; then
   `python -m pharmaos_license_cli.cli issue --customer ... --hwid $(cli hwid) --preset annual
--out rehearsal.license`. kid **2b5c2c97** is baked in `vendor_key.py`, so this licence is
   trusted by the real key ring — no design-branch rehearsal key is needed for captures. It is
   bound to this box's hwid **PHAR-OLWK-FUHV-5GUS-2FAC**; a different box needs its own licence.
7. **API and web.** `setsid uvicorn pharmaos_api.main:app --host 127.0.0.1 --port 8000`
   (PHARMAOS_ENV=development, DATABASE_URL above, PHARMAOS_DATA_DIR=.../data), then
   `POST /api/v1/license/activate --data-binary @rehearsal.license`, login admin. `cd apps/web &&
PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next build` (~40s).
8. **Capture.** `/tmp/real-shoot.sh <route> "<widths>" <themes>` logs in, exports
   REAL_ACCESS_TOKEN/REAL_REFRESH_TOKEN and runs `harness/real-route.mjs`. Every run overwrites
   `/downloads/real-stack-inventory-<size>-<theme>.png` — copy out between runs or a later run's
   file will be mistaken for an earlier state's.
   `seed_reorder_thresholds.py` now dials `127.0.0.1:5433` (override with PHARMAOS_PG_HOST/PORT)
   instead of the dead socket path.

## Dark parity state at 8c06d63e (served production build, real API and DB)

Captured in dark from `next build` + `next start`: batches tab at 390 and 1440 (clean), batch
drawer at 390 and 1440 (clean), settings dialog at 390 (clean, labels «اطلب عند | مخزون الأمان |
سقف المخزون | الرف»). A quarantined batch (QTN-2026-001, 120 units, 18.00 cost) was seeded so
«محجورة» carries a number: value 2160.00 against a «غير قابل للبيع» card that names its basis.
Still missing: settings dialog at 1440 in dark, and the row menu from the served build (only a
harness frame so far).

**Defect found and routed to the design lane, not fixed here:** the neutral badge paints
`bg-surface` (`packages/ui/src/badge.tsx:11`), which is distinct from a white row in light but
identical to the card surface in dark, so the «نفدت» state is the only state in the batches
column with no pill in dark. Measured: light fill (248,250,252) on a white row; dark fill
(17,24,39), the same as the surface behind it. Every neutral badge in the app shares it.

## What did not work / traps

- The sandbox restarted mid-round and killed postgres and the API; the stack script brought it back
  but the login step 401'd, and the first shoot captured `/login`. Always read `commit` and `h1` in the
  frame metadata before believing a capture.
- Adding a column to the batch drawer pushed the acts onto two lines; only the frame showed it. The
  build was green. Widen the sheet (`max-w-5xl`) and keep the acts `flex-nowrap`.
- `check-bidi.mjs` and `check-icons.mjs` refuse to run when their measured bundle is older than
  `src/app/(app)/inventory/page.tsx`; run `node harness/render.mjs <page>` first. `check-raw-keys.mjs`
  passes (2825 text nodes, 0 key-shaped tokens).
- `harness/check-table-shape.mjs` does not exist at that path (MODULE_NOT_FOUND); the comment that
  references it is stale.
- Evidence staging: `.hillclimb/` is in `.git/info/exclude` and will NOT survive the lane. The brief
  and the frame manifest are copied into `docs/handover/` for that reason; the PNGs are not in the repo.

## Capture traps, print traps (2026-12-18, POS/print round)

Two zero-panel and zero-content results that each look like a product defect and are not:

- **A dev build on `127.0.0.1` renders the shell and no page content.** Next blocks its own dev
  resources from a `127.0.0.1` origin ("Blocked cross-origin request to Next.js dev resource
  `/_next/hmr`"), the app never hydrates, and every `[data-*]` node count comes back 0. The same
  request against `localhost:<port>` renders. A zero-panel result on a dev build is a capture fault
  first, a route defect second. (On a PRODUCTION build, `/design` answers 404 on purpose:
  `src/app/(app)/design/layout.tsx` calls `notFound()` when `NODE_ENV === 'production'`. Do not
  "fix" that guard.)
- **`Page.captureScreenshot { captureBeyondViewport: true }` captures the outer document, which is
  not this app's scroll container.** It returned content ending at ~990px with 1000px of white
  below, while the panels on the page measured 2328px tall. Plain viewport captures are what a
  person sees; for anything taller, scroll and stitch or capture the element, not the document.

Print, in the order the traps bite:

- `@page { size: 80mm auto }` is invalid in Chrome and silently falls back to Letter.
- Named pages are ignored: `@page receipt-roll { size: 80mm 297mm }` with
  `.receipt-sheet { page: receipt-roll }` still printed Letter, two pages.
- `visibility: hidden` keeps a box in layout, so the screen behind a printable block still
  paginates: the POS shell measured 1294px inside the page box and the job came out as three pages.
  The print block hides with `display: none` on everything that does not contain a printable block.
- `.bg-surface` (`!important`, class) beats `body` (`!important`, element): the white sheet needs
  `:root body`, or 175mm of `#f8fafc` tint prints under the receipt.
- The page box belongs to the print JOB, not the stylesheet: `src/lib/print-page.ts`
  (`printPageBox`) measures the printable block on a clone at the paper's width - the real block is
  `display: none` on screen and measures 0 - injects `@page { size: 80mm <height+4mm>mm; margin: 0 }`,
  prints, and drops the rule on `afterprint`. A document-global `@page` narrowed the settings
  recovery key sheet to 80mm, because it shares `.receipt-print` with the till receipt.

- **The dev keystore is relative to the CWD the API was started from.** Secrets fall back to
  `./.pharmaos-devkeys` when no OS keyring exists, so restarting `uvicorn` from a different
  directory generates a fresh set of keys: the stored licence no longer verifies and the API answers
  `423 Locked` on `/auth/login` **and** on `/license/activate`, which reads like a broken licence
  rather than a broken working directory. Start it from the repo root, the same place the previous
  process was started, or the whole stack looks unlicensed.
