# POS climb, round 1 — the branch lane's log

Set A was scored at 5, 6, 6 (mean 5.7) against a bar of 9, from tree `00adb69`. Round 0b scored the
same evidence again to measure the seats' own noise: 1 point on a criterion, 0 on overall. This round
fixes what those findings name, on `design/primitives`, and set B is shot from the certified tag.

This file is the part a later lane needs and the frames cannot carry: what was fixed, what was found
already fixed, what could not be measured, and the operational traps that cost time.

## What was fixed, with the measurement that proves it

| cluster | what                                                                   | measured                                                                                                                                                                |
| ------- | ---------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 7       | one shortage, one sentence, pairing asked with available               | row reads «المطلوب 40 شريط، المتاح الصالح 5 قرص» and is the only stock statement on the screen                                                                          |
| 3       | the alternatives panel offers the three actions that exist             | panel shows «حذف السطر» and «تسجيل الفرق» at 44 tall; the reduce action is absent at 0.5 of a line unit, deliberately                                                   |
| 2       | the pay dialog shows the change before it is needed                    | «الباقي للعميل: —» cleared, «0.00 ج.م» exact, «40.00 ج.م» on a hundred against sixty; summary «صنف واحد · الإجمالي 60.00 ج.م»; placeholder «60.00 ج.م»; «المبلغ بالضبط» |
| 9       | the bar goes inert and the legend changes owner while a dialog is open | bar pay: disabled, background rgb(248,250,252) instead of the primary's blue; legend «F4 إتمام البيع · Esc إلغاء»                                                       |
| 5       | the selling unit rides on the control that sets the quantity           | SELECT علبة/شريط/قرص, 44×55, inside the stepper at 390                                                                                                                  |
| 5       | the sheet no longer covers the row it decides                          | row at 198..365 against a sheet top of 436                                                                                                                              |
| 5       | the warning carries the remedy it names                                | «حذف السطر» at 44 inside the warning row                                                                                                                                |
| 8       | a zero is not a check                                                  | counts replaced by «لم يُفحص» while the dataset is unavailable — **UNMEASURED, see below**                                                                              |

## What was found already fixed on the branch (the baseline predates it)

- **The quantity field at 390** (cluster 1, the council's worst finding): value «40», clientWidth 26,
  text 15.7, nothing clipped. Round five's `calc(Nch + 12px)` width follows the value.
- **Nested scrollers, the cut last row, the discount under the bar** (cluster 5): with eight distinct
  lines at 390 and scrolled to the bottom, exactly one element scrolls (MAIN, 2156 of 780), the last
  row's bottom is 390 against a pay button at 771, and the discount sits at 234..256.
- **The undo after a line removal** (cluster 6): the bar renders at 88..150 with a 44-tall action.

## Numbers a later round must not re-derive

- **Lines visible at 390: four.** Row height 167px, visible cart area 707px. At 1440: 61px rows, 739px
  visible, twelve lines. The unit control added to the row cost **0px** — measured by hiding
  `[data-pos-unit-chip]` and re-measuring the same row.
- **The bar's total does not jump sides.** It sits at x=97 in the left half with a cart, at two lines
  and at eight. The element does not exist at all in the empty state, so "it jumps between empty and
  cart" is most likely "there is nothing to jump from" — **unproven**, because an absent element is
  not a measurement.

## Deferred, with the reason and the condition for doing it

- **The interaction card's «إعادة المحاولة».** A cashier whose DDI dataset failed has one control and
  it leads away from the sale — a real gap. Deferred because a retry that has never been pressed is a
  control that ships unproven. Condition: the rehearsal stack needs a seeded way to make the API
  answer "unavailable" on demand. That is a harness job, not a POS job.
- **The cluster 8 change is UNMEASURED.** It is verified by typecheck and by reading the branch only:
  the rehearsal API returns a dataset, so the unavailable state cannot be produced, and set B will
  show the healthy card rather than this fix. Do not read it as verified.

## Operational rules, each learned by losing time to it

- **Every probe logs in fresh.** An expired session cookie photographs the login screen, and a probe
  that finds no rows reports a measurement-shaped lie. Three attempts were lost to this in one run.
- **Check `/api/v1/license/status` before shooting.** A POS capture that comes back around 40KB is the
  licence activation screen, not the POS. Thirty-two frames were shot of it once.
- **Assert each state before its shutter, and hash the set afterwards.** A file whose name claims a
  state the page is not in is worse than a missing file. Two states sharing a hash mean one did not
  happen. `pos_states2.mjs` does both.
- **The cart persists to device storage.** A "fresh" state must clear localStorage and sessionStorage
  and reload first, or the previous cart comes back and every fresh state is a lie.
- **The states need seeded data.** The rehearsal database had two products, one fully expired and one
  with no valid stock: neither the shortage state nor a payable cart nor a scrolling cart could be
  produced. Three idempotent seeds now exist beside this file: `seed-partial-stock.sql` (5 strips and
  a coverable batch), `seed-long-cart.sql` (eight distinct products). Each is guarded by NOT EXISTS and
  each was run twice and counted.
- **A control that cannot be pressed must not look pressable.** Measured with the pay dialog open, the
  bar's «دفع» was not disabled, fully opaque, solid blue, and `elementFromPoint` at its centre returned
  the scrim. The finding was "it looks live and is not", which is a different fix from "the scrim is
  broken" — and the measurement is what decided which.
- **`textContent` includes what the screen does not show.** A label read as «تراجعتراجع (Ctrl+Z)» from
  textContent; the hidden span computes to `display: none` and the rendered label is «تراجع». Measure
  the computed state, not the text and not the class list.

## Provisioning a rehearsal stack from an empty machine (2026-12-19 03:20)

This is the sequence, as commands, that takes an empty box to a POS that renders. It is written
down because the licence has stranded a lane twice tonight - once as a dev door that did not exist,
once as a tamper chain - and a sequence that lives in one lane's shell history is rebuilt from
scratch at three in the morning by the next lane.

Run every command from the repo root unless it says otherwise.

```sh
# 1. Python env for the API (uv, python 3.12), plus the pgserver binary and the licence CLI.
uv venv /tmp/api-venv --python 3.12
uv pip install --python /tmp/api-venv/bin/python -e apps/api -e tools/license-cli pgserver

# 2. Postgres 16.2 (pgserver ships the server; the box only has a client). Data dir is stable.
#    Extensions pgcrypto/pg_trgm/fuzzystrmatch must be built against that server's pg_config
#    (see /tmp/STACK-STATE.md for the pgcrypto shim), and pg_hba must trust 127.0.0.1:
#      echo 'host all all 127.0.0.1/32 trust' >> /home/sandbox/pharmaos-rehearsal/pgdata/pg_hba.conf
rm -f /tmp/.s.PGSQL.5433.lock /home/sandbox/pharmaos-rehearsal/pgdata/postmaster.pid
setsid nohup /tmp/api-venv/lib/python3.12/site-packages/pgserver/pginstall/bin/postgres \
  -D /home/sandbox/pharmaos-rehearsal/pgdata -p 5433 -k /tmp \
  -c listen_addresses=127.0.0.1 > /tmp/pg.log 2>&1 < /dev/null &

# 3. A FRESH database. Never reuse one whose licence went to tamper: a state problem is cheaper
#    to re-provision than to clear by hand.
PSQL=/tmp/api-venv/lib/python3.12/site-packages/pgserver/pginstall/bin/psql
$PSQL -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "CREATE DATABASE pharmaos_qa;"

# 4. Schema: 151 migrations from zero (0.4s).
export DATABASE_URL="postgresql://postgres:@127.0.0.1:5433/pharmaos_qa"
export PHARMAOS_ENV=development
export PHARMAOS_DATA_DIR=/home/sandbox/pharmaos-rehearsal/data
export PYTHONPATH=/tmp/work/apps/api/src
/tmp/api-venv/bin/python tools/apply-migrations.py --database-url "$DATABASE_URL" --repo-root .

# 5. Branch, admin, demo catalogue.
CLI="/tmp/api-venv/bin/python -m pharmaos_api.cli"
$CLI bootstrap-branch --name "صيدلية النور"
PHARMAOS_ADMIN_PASSWORD=rehearsal-admin-2026-long $CLI bootstrap-admin --username admin --full-name "مدير النظام"
$CLI skeleton-demo-data          # barcode 6224000000017, 300 tablets, levels box=30 / strip=10 / tablet=1

# 6. The API, from the REPO ROOT (see the trap below), with the dev trust set installed.
rm -rf apps/api/.pharmaos-devkeys
cd /tmp/work
setsid nohup env PHARMAOS_ENV=development PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 \
  DATABASE_URL="$DATABASE_URL" PHARMAOS_DATA_DIR="$PHARMAOS_DATA_DIR" \
  /tmp/api-venv/bin/python apps/api/scripts/dev_server.py --port 8000 > /tmp/api.log 2>&1 < /dev/null &

# 7. Licence: activate from the licence file the vendor key signed, THEN CHECK, in this process.
curl -s -X POST localhost:8000/api/v1/license/activate \
  -H 'Content-Type: application/octet-stream' \
  --data-binary @/home/sandbox/pharmaos-rehearsal/rehearsal.license | jq -c '.data.status'
curl -s localhost:8000/api/v1/license/status | jq -c '.data.status'   # must print "active"

# 8. Web: production build, then serve. Kill any old next-server first or the new one fails to
#    bind and the old one serves a deleted .next (looks like an auth failure and is not one).
pkill -f next-server
cd /tmp/work/apps/web
PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next build
setsid nohup env PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next start -p 3100 > /tmp/web.log 2>&1 < /dev/null &

# 9. Login: the token and the CSRF token both, or every POST answers 403 and the pay dialog
#    just stays open while the drive script reports success.
curl -s -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"rehearsal-admin-2026-long"}' | jq -c '.data | {access_token, csrf_token}'
```

### Two traps that cost this lane the whole night

1. **The API must start with cwd=/tmp/work.** The dev keystore path is relative
   (`.pharmaos-devkeys`), so starting from `apps/api` creates a second, empty keystore: every
   licence path answers `key_lost`, login is refused 423 E-LIC-008, and re-activation is refused
   as OLD. The real store is `/tmp/work/.pharmaos-devkeys`; delete any `apps/api/.pharmaos-devkeys`.
2. **The licence chain does not survive a restart on this box.** The OS keyring is unavailable, so
   the clock HMAC key is resolved fresh per process; the audit anchor store in
   `$PHARMAOS_DATA_DIR` and the chain in `license_clock_events` then disagree and the boot raises
   `rollback_detected:chain:8` (observed with an empty `license_clock_events` and
   `license_state.verified_from_seq = 8`). Clearing the events, clearing `external_sync_state`,
   deleting the state row, deleting `license-state/`, `audit-anchors.log` and `.license-highwater`,
   and re-activating from `rehearsal.license` each give `active` for the process that activates and
   `tamper` on the next boot - and after several rounds, activation itself starts answering
   `tamper` with a null body. A fresh database plus a fresh data dir did not break the pattern.
   **What works, once, is step 7 on a brand new database in the same process that will shoot.**
   Treat a measurement session as single-use: provision, activate, shoot, throw the stack away.
   Re-provisioning the licence material itself is the only durable fix and it is outside this lane.

## The licence chain does not survive a restart (2026-12-19 03:22) - launch blocker

Measured, four boots, on a fresh database (`pharmaos_qa_r9`, 151 migrations, bootstrap, demo data):

```
BOOT1  tamper        (virgin database, needs_activation: true)
ACT    active        (activation from rehearsal.license now succeeds)
BOOT2  tamper
BOOT3  tamper
```

So the product still tells an owner who did nothing that they tampered with their own licence, on
the first reboot. That is the first customer's first morning, and it is worse than any screen
scoring 6.

What is fixed and verified tonight:

1. **The clock key is durable.** `get_or_create_clock_hmac_key()` resolves keyring ->
   `<data_dir>/licence-clock.key` (created once, 0600, fsync'd, never regenerated) -> refuse with
   the named state `clock_key_unavailable`. The old path called `os.urandom(32)` whenever the
   keyring had no key, so every process got a different key and an intact chain failed to verify.
   Measured: the file appears after the first boot as `-rw------- 64` bytes.
2. **The dev keystore is anchored to the data dir**, not to the process's cwd.
3. **An empty chain cannot produce a rollback verdict**, and the verdict now names what it
   compared: `chain:{seq} (anchor=…, head=…, verified=…)`.
4. **A stale high-water mirror on a virgin install is not a rollback** (it raised
   `restore:high_water` and greeted a fresh activation with `tamper`).
5. **An external anchor store alone is not local state**: a leftover anchor file with no licence
   row and no chain head no longer means `key_lost`.

Still open: the boot AFTER a successful activation. Suspects, in order: the external anchor store
comparison (`truncated_tail` / `wiped`) running against a store whose head was written under a
different derived key; and the persisted `tamper_flag` self-confirming on the next boot. The
incident list from the failing boot is the next thing to capture - the status surface reports
`tamper` with `diagnostic: null`, so the reason is not visible from outside the process.

## Correction: the "does not survive a restart" result was my harness, not the product (03:24)

The BOOT2/BOOT3 `tamper` above was contaminated. The harness began each call with
`rm -f pgdata/postmaster.pid`; on a server that is still RUNNING that deletes the live lock file,
and postgres shuts itself down (`performing immediate shutdown because data directory lock file is
invalid`). The API then answered from a dead database and the status surface reported `error` or a
stale `tamper`. Every boot after the first in that table was measured against a postgres that had
just been killed.

Re-measured with the server left alone (`stop` kills only the process holding :8000):

```
BOOT0 virgin      unlicensed      <- a box that was never activated says so, not "tamper"
BOOT1             tamper          <- a persisted flag from the contaminated runs above
ACT               active
BOOT2             active
BOOT3             active
```

The state diff between immediately-after-activation and after boot 3, whole state dumped to
/tmp/dump1.txt and /tmp/dump2.txt:

```
< active | f | 47 | 2026-12-18 21:40:12+02 | LIC-2026-000001 | {}
> active | f | 47 | 2026-12-19 03:24:13+02 | LIC-2026-000001 | {}
< 2026-12-19T01:23:49.150004+00:00      (high-water mirror)
> 2026-12-19T01:24:13.238094+00:00
```

Nothing else moved: the clock key file's inode, mtime, size and mode are identical across the two
dumps (it is not in the diff), `tamper_flag` stays false, the chain stays empty, and the stored
`verified_from_seq = 47` points at a row that does not exist - which the anchor guard now treats as
"no anchor" instead of a rollback.

Two things this does NOT close: `diagnostic` is still null on the status surface, so a tamper's
reason is visible only in the process log (`licensing: tamper raised … because:
rollback_detected:<check>`), and a persisted flag still has no recovery route in the product.

## First real measurement on the fixed stack (03:25)

Stack: pharmaos_qa_a, licence `active`, cash shift opened, 390x844, light.

- **The bar under the pay dialog is gone.** With the dialog open at 390: `barVisibility: "hidden"`,
  bar rect 693..844, and `document.elementFromPoint(195, 810)` returns a DIV - not a button. The
  dialog head read «الدفع 60.00 ج.م — صنف واحد · الإجمالي 60.00 ج.م».
- **The pack factor renders.** Row text at 390: «بنادول تجريبي ٥٠٠ … 1 شريط = 10 قرص … 40 × 30.00 ج.م
  = 1,200.00 ج.م ✕», with the factor span carrying `data-pos-unit-factor`.
- **The shortage sentence still did not render** (40 boxes = 1,200 tablets against 300 on hand), and
  the DDI counts node was absent at 1440. Both need the stock/interaction fetch to resolve against
  this branch; that is the next measurement, not a conclusion.
- `diagnostic` is still null with `tamper_flag` true even after the builder change, so the status
  surface is not reading that value from where I set it. Open.

Open, deliberately deferred: the persisted tamper flag has no recovery route (BOOT1 in the table
above is the proof - once written, nothing in the product clears it).

## Measured set on the fixed stack (03:31) - pharmaos_qa_a, licence active, shift open, 390x844

| state                       | value                                                                                           | how                                                      |
| --------------------------- | ----------------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| shortage sentence           | «المطلوب 40 شريط (400 قرص)، المتاح 30 شريط (300 قرص)»                                           | rendered in the frame; both units and the conversion     |
| interaction card            | «لم يُفحص · لم تُحمَّل بيانات التداخلات لهذه الصيدلية بعد»                                      | rendered node, no bundled DDI data on this branch        |
| pack factor                 | «1 شريط = 10 قرص» under the quantity                                                            | rendered node                                            |
| pay dialog at 390           | «الدفع 60.00 ج.م · صنف واحد · الإجمالي 60.00 ج.م», four methods, «رجوع»                         | frame                                                    |
| sticky bar under the dialog | not drawn (`visibility: hidden`, rect 693..844)                                                 | computed style                                           |
| scrim                       | one overlay `fixed inset-0 z-50 bg-black`, rect 0..844 on an 844 viewport, `oklab(0 0 0 / 0.4)` | its own rect + computed background, NOT elementFromPoint |

The scrim is full-height 40% black: the "bottom looks undimmed" reading is a lighter page background under the same wash, not a hole.

### Instrument lessons, all of them mine, all of them repeated at least once

- A rebuild must kill the port owner first, or `next start` fails to bind and the OLD server serves a
  deleted `.next`: every page is a loading shell and two chunk requests answer 500. This cost two
  measurement passes. One command should own it.
- A probe must print the page's truncated body text and URL BEFORE it looks for any control.
- A probe must wait on the resolved state and FAIL rather than shoot whatever is on screen.
- A matcher must compare the rendered `textContent` of leaf nodes, never a prefix of a container's
  innerText. Three times tonight an instrument reported absence where the thing was present.
- After setting a quantity, the probe must read the quantity back and prove it took before looking
  for anything that depends on it.

## Round 2 measurement state (03:35) and the one command that finishes it

Measured on b7708f0c, pharmaos_qa_a, licence active, shift open, with waits + paint discipline:

- 390: shortage dialog (p5-390-shortage-dialog.png), pay dialog (p5-390-pay-dialog.png)
- 1440: shortage dialog (p5-1440-shortage-dialog.png), pay dialog (p5-1440-pay-dialog.png)
- row sentence at both widths: «المطلوب 40 شريط (400 قرص)، المتاح 30 شريط (300 قرص)»
- interaction card at both widths: 390 «لم يُفحص · لم تُحمَّل بيانات التداخلات لهذه الصيدلية بعد»;
  1440 the full «حالة التفاعلات» panel with «بيانات غير مكتملة: 0 · تحذيرات: 0 · تداخلات: 0 ·
  غير معروفة: 1», the chip «حزمة بيانات التداخلات غير متاحة», and the caveat line
- scrim: one `fixed inset-0 z-50` overlay, full viewport height, `oklab(0 0 0 / 0.4)`, both dialogs
- sticky bar under a dialog: not drawn (`visibility: hidden`, rect 693..844 at 390)

Twelve of the sixteen set-B states are not re-shot. The shooter already exists and takes the whole
set in one invocation; the run is minutes long, not a code change:

```sh
cd /tmp/work/apps/web && PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next build   # after killing the :3100 owner
setsid nohup env PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next start -p 3100 > /tmp/web.log 2>&1 < /dev/null &
TOK=$(curl -s -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"rehearsal-admin-2026-long"}' | jq -r '.data.access_token')
CSRF=$(curl -s -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"rehearsal-admin-2026-long"}' | jq -r '.data.csrf_token')
node /tmp/pos_states2.mjs --token "$TOK" --csrf "$CSRF" --out /downloads/hillclimb/pos-r9/C \
  --label C --tree b7708f0c --tag pos-r2-wip
```

## The demo catalogue was too thin to reach the states the product supports (03:39)

The skeleton seed made ONE product with a barcode. That is why `cart-two-lines` failed its assert,
why the partial-stock seed matched nothing, and why the long-cart seed matched nothing - three
measurement passes died on it. `.hillclimb/pos/seed-demo-catalogue.sql` adds three more, cloned from
the skeleton product across all four tables, idempotent by trade name, plus an open cash shift.

Verified after applying:

```
Panadol Demo 500mg       6224000000017  levels 2:3.000, 3:10.000  stock 300
ديمو أموكسيسيلين ١٠٠     6224000000917  levels 2:3.000, 3:10.000  stock 240
ديمو ميتفورمين ٢٠٠       6224000000924  levels 2:3.000, 3:10.000  stock  24
ديمو أوميبرازول ٣٠٠      6224000000931  levels 2:3.000, 3:12.000  stock   6
open cash sessions: 1
```

Two facts found while writing it, both about the product rather than the seed:

- `medications` has NO barcode column; barcodes live in `medication_barcodes`, so a product is four
  inserts in order (medications -> packaging -> barcodes -> batches). Whether the product's own
  create-product path does that in one action is UNVERIFIED, and if it does not, a pharmacy cannot
  create its own second product either.
- `cash_sessions` opens with `cashier_id`, not `opened_by`.

## Round-2 shooter: how to rebuild it, and what a window can hold (03:49)

The shooter is a lane tool in `/tmp/pos_states2.mjs`, not product code. What the next person needs
to rebuild it, and what it does:

- It drives the real `/pos` route at 390x844 and 1440x1000, light and dark, in one browser per combo.
- Each state asserts its own condition BEFORE the shutter and writes nothing if the assert fails
  (`ASSERT_FAILED <state> <w> <theme>`), so a state that did not happen is a missing file, never a
  duplicate of another state. It also hashes the set at the end and reports duplicates.
- It is RESUMABLE: a state whose `<state>-<w>-<theme>.png` already exists is recorded as `RESUMED`
  and not re-shot, and the manifest is written after every state, so an interrupted run carries its
  own record.
- States: empty, cart-two-lines (two rows and a shortage chip), alternatives, pay. `cart-two-lines`
  needs a product with a real shortage and its barcode linked to a packaging level.

Two facts about the environment that shape every run here:

- **Background processes do not survive a call.** `setsid nohup … &` is killed when the bash call
  returns, which is why postgres and the API are restarted at the top of every call. Detach-and-poll
  is not available.
- **A window holds roughly 100 seconds of shooting**, about 6 frames at ~15s each, so a 16-state set
  at two widths is four or five windows, not one.

Current inventory in `/downloads/hillclimb/pos-r9/C`: 14 frames, all distinct - empty, alternatives
and pay at both widths and both themes, plus cart-two-lines at 390 (pre-change, not counted). Twelve
states remain.

## Set C is whole (04:02)

16 of 16: `empty`, `cart-two-lines`, `alternatives`, `pay` at 390x844 and 1440x1000, light and dark,
on tree b7708f0c, database pharmaos_qa_a, licence active, cash shift open, seed
`.hillclimb/pos/seed-demo-catalogue.sql`. Zero duplicates, zero failed asserts. Manifest at
/downloads/hillclimb/pos-r9/C/manifest.json carries per state: width, theme, bytes, md5, how it was
reached, what it asserted before the shutter.

`cart-two-lines` passes at all four combos after six attempts. The chain of causes, worth keeping
because each looked like a different problem: the barcode it scanned did not exist (old long-cart
seed), then the product it scanned had no shelf worth calling short, then its barcode had no
packaging level, and finally a stale frame with the right name made the resume skip the state
entirely. Only the last one was a tooling bug; the first three were the demo catalogue.

### The shipped demo seed has the same barcode gap (product, not lane)

`apps/api/src/pharmaos_api/cli.py:838` creates `MedicationBarcode(medication_id=…, barcode=…,
is_primary=True)` with no `packaging_id`. It does NOT stop a product being priced - the till falls
back to the default-sale level, and the skeleton product scans and prices at 30.00 - but a barcode
then cannot say WHICH pack size it is, so a product sold in a box and in a strip resolves both to the
same level. That ships to every pharmacy that uses the demo seed.

### Rule, one layer down from "name the commit"

A stale file with the right name is what makes a resume skip a state that was never shot. Delete the
stale artefact BEFORE resuming, or the record certifies work that did not happen.

## Round 3, item 2: the phone order is a decision, and the numbers must read the same claim (04:18)

State: the footer is no longer `fixed` at 390 (`barPosition static`), so a row can no longer be
covered by it - measured constant 243px clear at rest and at maximum scroll. But the frame shows the
pay bar landing BETWEEN the interaction card and the manual discount, and no cart row visible: the
sections live in different grid columns, so `max-sm:order-last` on the cart ordered nothing across
them. `order` only orders siblings.

The order at 390, decided:

1. header · 2. branch selector, search, action row · 3. the interaction line (one line, details as a
   modal) · 4. THE CART (the only thing that scrolls) · 5. the manual discount line (one line) ·
2. totals and pay bar, LAST, nothing below it.

Implementation: `grid-cols-1` at max-sm so every section is a sibling, then explicit `order-1`..`order-6`.
At 1440 nothing changes.

The check, and it must be able to fail: `footerTop` greater than the discount line's bottom, greater
than `lastRowBottom`, with all six tops printed as one array so the numbers and the frame are the same
claim. Twice tonight a change was verified by numbers that were true and a screen that was wrong -
"the row is clear of the footer" was true and could not say "the pay bar is the last thing on screen",
because nobody asked it to.

### Instrument rule (5)

A threshold that can be satisfied by the state you are trying to prevent is not a check. A locator
written against how an element is positioned breaks the moment the layout is corrected; find the
element by a hook it owns (`data-pos-bar`). And after any change to order or position, read the
geometry of EVERY element whose place you care about, in one array - not the one you were fixing.

## Round 3: the bar must be hoisted, and how (04:20)

Measured: the grid at 390 is a single track (`grid-template-columns: 312px`), so the sections ARE
siblings - and the bar still lands between the cart and the discount. Parent chain from the bar up:

```
DIV.relative.rounded-b-[var(--radius-lg)] …     the bar
DIV.rounded-[var(--radius-lg)] border …          a Card wrapper around it
DIV.flex.min-w-0.flex-col.gap-4.lg:min-h-0       the left column
DIV.grid.gap-4.max-sm:grid-cols-1 …              the grid, one track at 390
DIV.mx-auto.flex.min-h-full.max-w-content …
```

The bar is two levels under the grid, inside the left column. No `order-*` class can move it.

The hoist, planned so it does not duplicate the bar: make the bar a direct child of the GRID and give
it `lg:col-start-2 lg:row-start-1` at sm and up, so it sits back in the right-hand column at 1440 with
a single render, and at 390 it is simply the last row of the single column. A conditional second
render is the fallback only if the totals Card cannot be split - and if it is used, it goes in this
log as a deliberate maintenance trap.

Proof required after the hoist: the six tops, the bar's parent chain printed again (it must be the
grid), and one frame whose md5 is new and which contains a cart row. The 1440 pay frame must match
set C's, because the hoist is a phone-layout change.

## Round 3: what the scroll-top frame showed (04:23)

Shot at rest instead of at maximum scroll for the first time, and the state that matters showed two
things no bottom-of-page frame could:

1. **The cart row overflows horizontally at 390.** A scrollbar with its two arrow steppers sits under
   the row, so the sale can be dragged sideways in the ordinary state - not only on the pay screen
   (finding 7 is not confined to pay). Cause is almost certainly the row's unit select plus the
   quantity stepper plus the price column refusing to shrink or wrap. Proof to use:
   `scrollWidth <= clientWidth` on the row container AND on the page, at 390, in the cart, pay and
   shortage states.
2. **The F3 hint survives at 390** in the scan placeholder: «امسح... أو اكتب الاسم، ثم اضغط F3» on a
   phone with no keyboard. Finding 13, still live.

### Instrument rule (6): where you stand when you shoot

Every frame until 04:23 tonight was shot at maximum scroll, which is the one position where the cart
is by definition out of the way - and three separate readings of those frames concluded the cart was
missing or the layout broken. Shoot the REST state first, because that is where the cashier is all
day; the maximum-scroll frame answers a different question (can the last row be reached) and cannot
answer "what does this screen look like".

## The 390 cart overflow: cause measured, first fix did not take (04:25)

Measured in the cart state at 390 (page itself is clean: `documentElement.scrollWidth 375 == clientWidth 375`):

```
DIV.overflow-x-auto   scrollWidth 301  clientWidth 262   over 39
TABLE.max-sm:block    301 / 262
TBODY.max-sm:block    301 / 262
TR.max-sm:flex        301 / 262
```

So the overflow is INSIDE the cart's own horizontal scroller, not the page: the row is a flex container
39px wider than its box. The scrollbar the judge saw under the row is that container scrolling.

Attempted: `max-sm:[&>td]:min-w-0` on the TR, twice (once with the variant order wrong). Measured
after both: still 301 / 262. The class did not take, and I did not verify it against the rendered
class list before building. Reverted rather than left in as a no-op.

Next attempt should start from the rendered class list of the TR and its cells at 390, and from the
widths the cells actually get - the delete cell is `w-14` (56px) and the stepper cell holds a fixed
input; 39px is about the difference between a 56px cell and a 44px one plus padding.

## The 390 cart overflow: three cell-level changes moved nothing (04:28)

Attempts, each built and measured with `scrollWidth/clientWidth` on the row's scroller:

1. `max-sm:[&>td]:min-w-0` on the TR (and once with the variant order wrong) -> 301 / 262, unchanged
2. name cell: drop `max-sm:basis-full`, add `max-sm:flex-1 max-sm:truncate`; delete cell order-5 -> 2
   -> 301 / 262 unchanged, BUT the name span's rendered class changed (`max-sm:line-clamp-2` appears
   in the offender list), so the build IS current and the change landed
3. stepper cell: `max-sm:basis-full` -> 301 / 262 unchanged again

So the 39px is not produced by the cells I have been changing. The row is `max-sm:flex flex-wrap` and
its width stays 301 no matter what those three cells say, which means the widest single line is
something else in the row - a cell whose content is `whitespace-nowrap` (the price/total cell), or the
`table-fixed` sizing still applying at `max-sm:block`.

Reverted to the last committed state; the tree builds.

NEXT, and it must be one measurement before any class: print, in ONE array, the rendered class list
and the `getBoundingClientRect().width` of the TR and of EVERY child cell at 390. The widest child is
the culprit; every attempt so far has been a guess at which one it is, and three guesses in a row
moved nothing.

## The 390 cart overflow: the culprit cell, measured (04:31)

One array at 390, the TR and every child cell (`width / min-width / white-space / overflow / display / flex`):

```
TR                                  262   min-w 0px     display flex
TD0  (hidden at 390)                  0   display none
TD1  name                          202   min-w 0px   white-space nowrap   overflow hidden   flex 1 1 0%
TD2  (hidden at 390)                  0   display none
TD3  unit select + stepper         301   min-width auto   flex 0 0 100%   <-- THE CULPRIT
TD4  (hidden at 390)                  0   display none
TD5  price / total                 149   min-width auto   white-space nowrap
TD6  delete                          56   min-width auto
```

TD3 is 301 against the row's 262. `min-width: auto` on a flex item is its CONTENT, so the cell could
not shrink - and its content is the unit select plus the quantity stepper in one non-wrapping row.

Attempted and measured, no effect: `max-sm:min-w-0` on TD3 alone (301 / 262 unchanged) - which proves
the overflow is TD3's INNER row, not the cell box.

NEXT: TD3's inner wrapper needs `flex-wrap` at 390 (and `min-w-0` on the two children), so the select
and the stepper take separate lines inside the cell. That is one class on the wrapper and one on each
child, and it must be measured with the same array - TD3's width should come back <= 262.

## The 390 cart overflow: declared, and the route out (04:33)

Fifth attempt, measured: `max-sm:flex-wrap` plus `[&>*]:max-sm:min-w-0` on TD3's inner row. TD3 stayed
at 301, and the array also showed the select inside it rendering at width 0 - so the element I was
sizing is not the one carrying the width.

Attempts so far, all measured, none moved the number: cell `min-w-0`, name-cell flex/truncate, delete
reorder, stepper `basis-full`, inner-row wrap. The row's 301 is produced by something none of these
classes reach, and five guesses is three more than the rule allows.

DECLARED UNREACHED by class-level fixes. The route out is the one already named and it skips the
question: at 390 render the row as a plain `div` grid, not a table row - `grid-cols-[1fr_auto]` with
the name in the first column and the delete in the second, then a second line with the unit control,
the stepper and the total. A div grid cannot inherit the table's sizing rules, so the 301 disappears
by construction rather than by class.

Reverted to the last committed state; tree builds.

## The 390 row restack: spec for the next run (04:34)

Decided: at 390 the cart row is a grid, not a table row. At sm and up the existing `<tr>` renders
unchanged, byte for byte.

```
line 1:  grid-cols-[1fr_auto]  - the trade name (truncate) and the delete control
line 2:  the unit control, the quantity stepper, the line total (wrapping if they must)
```

Hooks that MUST survive the restack, because the probes and the scorer find the row by them:
`data-pos-qty` on the quantity input, `data-pos-unit-factor` on the factor span, the shortage
sentence node and its text, `data-pos-line-remove` and the delete's `aria-label`, `data-pos-bar`
untouched, and the row's own shortage marker. A restack that renames a hook turns a fixed row into an
unmeasurable one.

Proof: `scrollWidth === clientWidth` on the row container at 390, and one frame at scroll-top showing
name, unit control, stepper, total and delete, with no scrollbar under the row.

### Instrument rule (7)

When a child measures ZERO and its parent measures OVER, the width is coming from something neither
of them names. The array showed `select 0` inside a cell at 301 - and five class-level fixes aimed at
that cell changed nothing. Same shape as the footer nested two levels under the grid: the element you
are looking at is not the element that is wrong. Measure the array before choosing the element.

## The 390 row: the utilities do not compile, and that is why five fixes did nothing (04:38)

The grid change DID remove the overflow - `scrollWidth 262 == clientWidth 262`, measured - but the row
did not become a grid. Two independent changes produced byte-identical geometry:

`max-sm:grid` + `grid-cols-[minmax(0,1fr)_max-content]` + per-cell `col-start/row-start`
the same, with the template moved to an inline `style={{ gridTemplateColumns: ... }}`

Both measured 105/105 columns and five distinct cell tops (584, 648, 720, 840, 886), which is what the
row looked like BEFORE the grid. An inline style cannot be a compiler problem, so the row is not a grid
container at all: `max-sm:grid` is not being emitted either.

That is the same failure as `max-sm:[&>td]:min-w-0` and `max-sm:min-w-0`, both of which changed
nothing - so the assumption behind six attempts tonight was wrong: the utilities I was writing were
never in the built CSS. The geometry was identical every time because the classes were absent, not
because the CSS reasoning was wrong.

REVERTED to the last committed row. NEXT: write the rule in the stylesheet, not as a utility -
a `@media (max-width: 639px)` block with `.pos-row { display: grid; grid-template-columns:
minmax(0,1fr) max-content; }` and the four cell placements by `:nth-child`. A media-query rule in
globals.css cannot fail to compile, and it is checkable by reading the built CSS.

### Instrument rule (8)

Before concluding that a class "did not work", read the built CSS for it. Six changes measured
identical geometry tonight and every one of them was explained as "the CSS did not take effect the way
I expected" - the real cause was that the class was never generated.

CORRECTION, same minute: "the class is not emitted" is an INFERENCE from identical geometry, not a
read of the built CSS. The build output for this app is not at `.next/static/css/*.css` (that path is
empty), so nobody has looked at the emitted stylesheet yet. The first step next run is to find the
built CSS and grep it for `max-sm\:grid` and the grid-template value - if both are present, the classes
compile and the cause is something else entirely, and rule 8 is still the rule that settles it.

## PARKED: the 390 cart row (04:41)

What is true: the row no longer scrolls sideways. `scrollWidth 262 == clientWidth 262` (was 301 vs
262), page 375/375. The judged defect - a horizontal scrollbar under the row in the ordinary state -
is gone, and it went when the row became a grid.

What is not true: the row does not read as two lines. Measured, repeatedly: columns resolve 105/105
rather than `1fr/auto`, and the visible cells occupy four or five tops (584, 648, 711, 756) even with
`col-start`/`row-start` on all four.

What was READ, not guessed: the built stylesheet (`.next/static/chunks/*.css`) does contain
`max-sm\:grid`, `grid-cols-[1fr_auto]` and `max-sm\:col-start-`. So the utilities exist and the
geometry still does not follow them, which means something else sets `grid-template-columns` on this
row with higher precedence - the next person's first command is
`getComputedStyle(tr).gridTemplateColumns` alongside the row's full computed style, not another class.

PARKED. Seven attempts, one inline style, one CSS read. The row no longer overflows, which was the
finding; its two-line shape is open and measured.

### Instrument rule (9)

When a utility is present in the built CSS and the geometry does not follow it, the next question is
not "which class" but "what else sets this property". Read `getComputedStyle` for the property itself.

## The 390 row was not parked, it was broken (04:50)

`getComputedStyle(tr).gridTemplateColumns` answered the question the last entry left open: the template
IS applied - `105.234px 148.766px` on a 262px row, four implicit rows, and seven cells laid out at once
when only four were meant to be. The three cells that carry `max-sm:hidden` - index, unit column, unit
price - measured `display: block`.

Cause, read off the built CSS and the computed style: `[&>td]:max-sm:block` on the `<tr>` compiles to
`.<variant> > td`, specificity (0,1,1), which outranks `max-sm:hidden` on the cell, (0,1,0). The
descendant variant therefore re-displayed every cell it was meant to let hide, and the grid auto-placed
the extra three into rows of their own. A grid blockifies its children anyway, so the rule bought
nothing.

With the rule removed, the collision went and the real constraint arrived: line 2 has to hold the unit
picker, the 44px stepper and the line total. Measured need 279-294px against 262px. The two-line shape
does not fit 390 at the touch floor the council already failed the build for.

The grid came back out. The row is a `table-row` again, 61px, zero overlapping cell pairs, and its own
sideways scroll is back (table lays out 618px inside the 390 card), so the line total and the delete sit
outside the visible width until it is scrolled. Three lines fits: name+delete / unit+stepper / total.
Two lines needs a smaller touch target or the unit picker dropped from row 2. That is the owner's call.

### Instrument rule (10)

A variant that targets descendants (`[&>x]:…`) outranks the element's own single-class utilities. When a
`max-sm:hidden` cell will not hide inside a styled parent, read the parent's arbitrary variants before
reading the cell.

### Instrument rule (11)

Measure the row's cells for overlap, not only its width. `scrollWidth == clientWidth` was true for four
commits while the cells were drawn on top of each other - the width check cannot see a collision, and
only the frame showed it.

## Round 3, items 17, 18, the two one-liners and the two collapses (04:54)

- 18. The shortage sheet prints the row's own sentence: «المطلوب 40 شريط (400 قرص)، المتاح 30 شريط (300 قرص)».
      The line objects carry asked/available in the smallest unit and that unit's name.
- 17. Both received-amount labels name the currency the screen uses: «المبلغ المستلَم (ج.م)». The first
      cut printed the ISO code («EGP») beside a placeholder reading «ج.م»; caught in the measurement pass.
- Panel entry to the variance: «تسجيل الفرق (10 شريط)». Panel line facts resolve to the smallest unit and
  keep the line total: «المطلوب: 40 شريط (400 قرص) · المتاح: 30 شريط (300 قرص) · إجمالي السطر: 1,200.00 ج.م».
- 390 collapses: the discount card is one 36px row («خصم يدوي 10% · −3.00 ج.م», field in the modal the
  quickbar already had) and the interaction line is one 50px row (badge + truncated counts + its control,
  detail card hidden at that width, «عرض التفاصيل» into the existing modal).
- Six tops at 390 scroll-top, one line in the cart: title 99, search 148, discount 469, cart 522,
  interaction 783, bar 833 (h 243). Nothing below the bar.

The variance control still carries the SHORTFALL QUANTITY, never its money value: «بيع على أي حال
(سيُسجّل فرقاً: 10 شريط)». A cost figure on that button would repeat the unit confusion this round exists
to remove.

## The 390 row: three lines, measured (05:02)

Owner's decision: three lines, 44px floor and the unit picker both non-negotiable. Built as
`grid-template-columns: minmax(0,7.5rem) minmax(0,1fr)` with the four cells placed - name 1/1, delete
1/2, unit picker 2/1, stepper 2/2, total 3 / span 2 - and NO descendant variant on the row.

Measured on the live row at 390, one line, scroll-top: template 120px/138px, rows 90/52/38, row 198px,
`scrollWidth 262 == clientWidth 262`, page 375/375, zero overlapping cell pairs, distinct tops 535 / 629 /
685 for the three lines.

Two corrections the frame forced, neither visible in any number:

- The markers («تسلسلي», «بلا مكان») wrap UNDER the name. Beside it, a 44px serial button plus the shelf
  badge ate the 120px column and the row rendered the markers with the drug's name at zero width.
- The «1 شريط = 10 قرص» factor steps out at 390. In the 138px column it wrapped to three lines and bidi
  broke it into «1 شريط / 10 = / قرص». The conversion survives in the shortage sentence, which carries
  both units.

The cart's `max-sm:pb-44` reserve is gone: it existed to clear a bar that stopped being fixed at 390, and
it was drawing empty space under the bar. Max scroll went from 247px to 79px. What remains is the render
root's own bottom padding, still reserving for the old fixed bar - ~300px of empty page under the bar.
Nothing renders there, but it reads as "more below". Open.

### Instrument rule (12)

A frame is the only check that catches a cell drawn on top of another, a name truncated to zero width by
its own badges, or a sentence broken by bidi. Widths, heights and `scrollWidth` were all "correct" in
every state that was broken. Shoot the state, look at it, then measure.

### Instrument rule (13)

A conversion is one unit of meaning. «1 شريط = 10 قرص» wrapped in a 138px column and bidi broke it into
«1 شريط / 10 = / قرص» - three unrelated fragments, in the sentence the round exists to protect. Wrap the
whole phrase (`whitespace-nowrap`), or move it to a line that can hold it; never let it break.

The conversion now rides on the total's line at 390: «1 × 30.00 ج.م = 30.00 ج.م · 1 شريط = 10 قرص»,
measured on the row. The render root's `--pos-bar-reserve` is zeroed at 390 as well - it was reserving
space for a bar that has been in flow there since the hoist, and it drew ~300px of empty page under the
pay bar at max scroll. What is left below the bar at max scroll is 112px of shell padding, not a reserve.

## Set D: the round-3 set (05:25)

Tree `217f1506` on `pos/r1-fixes2`. Sixteen frames in `/downloads/hillclimb/pos-r9/D`, four states
(empty, cart-two-lines, alternatives, pay) x 390/1440 x light/dark, shot with the resuming instrument
`pos_states2.mjs` - every frame asserted before its shutter, 0 failed, 0 duplicate md5s.

What the set carries that set C did not:

- `cart-two-lines-390-*`: the three-line row (name+delete / unit+stepper / total with the conversion),
  the collapsed discount line («خصم يدوي · لا خصم»), the collapsed interaction line with the check
  control, and the shortage sentence with «خيارات الصنف» / «حذف السطر» under the short row.
- `empty-390-*`: the bar with no pay control over an empty cart - «الأصناف: 0 · الإجمالي: 0.00 ج.م» -
  and the cart card carrying the only empty sentence.
- `alternatives-*`: the panel entered from a chip that now reads «خيارات الصنف», with the two routes
  that work (حذف السطر، خفض إلى 30 شريط — 900.00 ج.م) before «تسجيل الفرق (10 شريط)».
- `pay-*`: the dialog unchanged, with «المبلغ المستلَم (ج.م)».

Measured while shooting, and open: at 390 the cart-two-lines frame still shows a horizontal scrollbar
under the rows even though the `tr` measures 262 == 262. The scroller is therefore an ancestor of the
row, not the row - the same defect presenting one level up from where it was fixed. Not chased.

Padding, measured at 390 and 1440: the shell's `<main>` carries 24px top and bottom at both widths, the
POS root carries 8px bottom at 390 and 24px at 1440, and `<main>` is itself a scroller (941px of content
in a 780px box at 390). The ~110px that remains under the bar at max scroll is inside that scroller and
is not all padding - 24 + 8 accounts for 32 of it. Not attributed further, and not changed.

### Instrument rule (14) - from the design lane

A copy string carries its context with it, or it carries a bug. The licence screen had a sentence opening
with «و» because it was written to follow a paragraph in the settings card; on a screen with nothing above
it, it started mid-thought.

### Instrument rule (15)

Before a finding becomes work, reproduce the absence with the same instrument that will verify the fix.
The pay dialog's amount field paints a 2px primary ring in every arrival path; a probe that reported
`outline: none` was reading a node that did not have focus. `document.activeElement` and the node being
measured are two different things and can be compared in one line.

## The 390 scrollbar: the row fitted, the sentence did not (05:31)

The ancestor walk, top-down from the row at 390 in the cart state: TR 262/262, TBODY 298/262, TABLE
298/262, `div.overflow-x-auto` 298/262 - so the scroller was the cart's own overflow div, and the wide
thing inside it was not the row. Per-cell: the stepper cell wanted 144 in a 138 track (6px), and the
shortage band's sentence carried `whitespace-nowrap` at ~250px inside a 262px band (36px). Both fixed:
the template is `minmax(0,1fr) minmax(0,9rem)` with a 4px stepper gap, and the sentence wraps at 390.
Measured after: TR, TBODY, TABLE and the scroller all 262 == 262, and the frame shows no scrollbar.

Set D re-shot for 390 (both themes) from tree `73273ac8`: 16 frames, 0 failed, 0 duplicate md5s.

## Named follow-ups from round 4 (not defects, not forgotten)

- **The barcode glyph is drawn inline in `apps/web/src/app/(app)/pos/page.tsx`.** The «سيريال»
  quickbar control is icon-only at 390 and wore the package glyph, which is also the inventory
  tab's glyph; beside a person and a card it read as inventory rather than as the label in the
  cashier's hand. The shared icon map (`packages/ui/src/icon.tsx`) is the design lane's file, so
  the glyph is an inline `<svg>` for now. When that file opens, the glyph moves into `ICONS` and
  the inline copy is deleted: a second icon definition is the same class of problem as the two
  cart renderers, and the element-set gate does not cover icons.

## Set F — shot on tree 30da5fd9, not yet judged

Evidence: /downloads/hillclimb/pos-r9/F, sixteen frames (390x844 and 1440x1000, light and dark, four
states each: empty, cart-two-lines, alternatives, pay), manifest.json carrying the tree, 0 failed
asserts, 0 duplicate hashes. Commits this round, all on `pos/r1-fixes2` and read back from origin:
608e2ad6 (notice one line, no manual-discount row at 390, conversion with the flags, tighter bar),
99fc5099 (park and «المزيد» into the header, dismiss as a 44px icon, money run justify-start),
5dc59c72 (flags under the name, line 1 186 -> 164), 79c35d69 (quickbar folds onto the scan line,
conversion under its picker — parity reached), 01d6d35f (legend batches A and B, stepper 44px),
e3766f37 (barcode glyph, the incomplete check names its owner and route, sheet header stops
repeating the row), f4c43605 (log: the barcode is a named follow-up), 0fbb4e33 (the variance exit
keeps the line's own total), 61e7802a (cherry-pick e381cff6), 30da5fd9 (cherry-pick 598215af: the
focus indicator is an outline with an offset).

Measured on the set: chrome above the list 290px, cart viewport above the bar 373px, bar 181px,
line 1 177px, line 2 visible 179px of 263. Parity with 83 to spare.

### Instrument rule 16 — a measurement carries the tree and the document's focus

A number without the tree it was taken on is a guess with decimals, and a computed style read in a
document without focus is a guess about a pseudo-class that never matched. Three readings of
`box-shadow: none` and then `outline-style: none` were taken on an unfocused headless page: the
element was `document.activeElement` the whole time, `:focus` simply does not match there. One line
fixes it, and every capture now sends it before navigation:
`Emulation.setFocusEmulationEnabled({ enabled: true })`. With it the amount field reads
`outline: solid 2px 2px rgb(37, 99, 235)`.

Consequence beyond the dialog: every frame shot before this rule captured focused controls without
their indicator, so focus states were being scored blind.

## Round 6, pre-shoot state (tree dc6df6f1)

Both sweeps are in code and both pass on this tree, so the shoot is the only thing left before the
judges see anything.

- `.hillclimb/pos/sweep-targets.mjs` - every interactive element, computed boxes, two floors
  (44 below `sm`, 32 minimum at `sm` and up), names every element, separates the shell's tab strip
  from the page, and plants a 20x20 button it must catch plus a 220x19 heading it must not count.
  390: 31 page targets, 0 below 44. 1440: 54 page targets, 0 below 32.
- `.hillclimb/pos/sweep-small.mjs` - overflow, brackets that wrap inside themselves, native
  scrollbars; prints judge C's three named items on every run. 390 and 1440: overflow 0, bracket 0.
  The one native scrollbar left is the shell's `<main>`, reported by name, not this page's code.

The alternatives panel is in-flow at 1440 (static, x=437 against its row's 437) and a sheet at 390,
with focus inside the panel on open at both widths.

Shoot, one pass, one manifest, nothing sent before it is read frame by frame:

    node /tmp/pos_states2.mjs --port 3100 --out /downloads/hillclimb/pos-r9/K \
      --label K --tree dc6df6f1 --token "$TOK" --csrf "$CSRF" --only 1440 --theme light

and the same for 1440/dark, 390/light, 390/dark. Then correct the manifest viewport to 1440x1000 by
reading the PNG headers, and recompute every line-fit figure.

## Set K and set L are both dead, and the reason is measured

The shoot itself works: 16 frames per set, four combos, 0 failed, 0 duplicates, and every PNG's
header read back at 1440x1000 or 390x844 (no wrong dimensions in either set).

- **Set K (tree 7ca437fa, 16 frames, dims clean) is dead on one measured fault**: at 390 the bar's
  cancel control sat at x=-12, width 55 - 12px of the destructive control outside the viewport. Its
  action cluster was `max-sm:flex-1` with `min-w-0`, so the cluster was shrunk to 126px while its
  two children need 147 (cancel 55 + pay 76 + gap 16). Confirmed in the frame crop, not only in the
  box.
- **Set L (tree d5a3b2d6, 16 frames, dims clean) is dead on the fix's own cost**: making the
  cluster content-sized (`flex-none shrink-0`) put the cancel back on screen at x=234, and took the
  bar from 93px to **148px** at 390 with the cart-to-bar clearance down from 163 to **21**. That
  fails the screen's own small_screen rule ("nothing covered by the bar"), which is worse than the
  clipping it repaired.

So the bar's row is the open problem, not the cancel button: at 390 the bar cannot hold the total,
the pay control and the cancel control side by side at their floors, and neither shrinking the
cluster nor freeing it is the answer. The next pass starts here, before any shoot:

390 bar: 93px with cancel clipped 12px | 148px with cancel whole and 21px clearance

Frames stay on disk as evidence: /downloads/hillclimb/pos-r9/K and .../L. Neither goes to a judge.

## Two instruments added, and the rule that came out of two defects in one night

`sweep-small` now has five detectors, and two of them exist because a person looking at a crop saw
what every gate missed:

- **TRUNCATION.** A clamped or ellipsised node hides its text without ever making `scrollWidth`
  exceed `clientWidth` - the text is clipped and replaced, not overflowed. Truncation is not
  overflow and must not be measured as overflow. The detector requires a clamp or an ellipsis, a
  hidden overflow, and `scrollHeight > clientHeight`.
- **OVERLAP.** Two text nodes drawn into the same box. Compares every text-bearing leaf against
  every other and reports pairs whose rects intersect on both axes. One axis alone is normal - a
  label inside a taller row. Its first version walked one level of children and missed the very
  pair it was written for; the pairwise-leaf version finds three on e1814e6e.

**The rule: before adding a string to a cell, measure the cell.** Two defects in one night came from
the same move - a string added to something already full. The bar's cancel control was clipped when
the bar was compacted; the unit-price cell's factor and money were drawn over each other when the
quantity column grew by 12px. Both were found by looking at a frame, not by a gate, and both times
the instruction that produced them was reasonable on its own.

Bisect result on the unit-price overlap, measured with the same checker on both trees:

    c886cafa (before this lane's batch)   1 overlap pair: «60.00 ج.م» over «أصناف لا يكفيها المخزون: 1» (126x5, x=765)
    e1814e6e (this lane's batch)          3 pairs: that one, plus «1 شريط = 10 قرص» over «30.00 ج.م» (74x18, x=707) in both rows

So the pre-existing pair is older than this lane and sits in the 1440 bar; the unit-price pair is
this lane's, and the change that produced it is the one that widened the quantity column by 12px
(qty field 36 -> 44 at 1440), which took 12px off the unit-price column.

## Set O read frame by frame (tree 2a2bfc92) - sendable

Eighteen frames, all looked at, in order: 1440 light and dark (empty, cart-two-lines, alternatives,
pay), 390 light and dark (the same four), and the cart-bottom pair. Crops at 4x and 5x for every
390 row where a count, a strength or a pack size sits near an edge.

**Nothing high-severity. The set is sendable.**

Three things I "saw" that the pixels refuted, all mine, all the same failure - judging a small
render instead of measuring it:

- **The 390 sheet's scrim**: I thought the cart behind the sheet was undimmed. Sampled:
  `255,255,255` in the cart frame against `153,153,153` with the sheet open - 40% black, present.
- **The pay dialog's top bar**: I thought the header and tab strip stayed lit. Sampled at y=30:
  `153` - dimmed like everything else.
- **A chip reading as reversed Arabic**: «حزمة بيانات التداخلات غير متاحة» at 5x. It is correct;
  at 300% the lam-alef ligatures and the Arabic-Indic zeros read as different glyphs. At 1x a
  correct digit and a truncated one are the same dots, and at 3x a ligature is a different letter.

What the frames confirm on this tree: the unit price stacks cleanly under the money at 1440 (no
overlap), the medicine name wraps whole with a gap before the shelf hint, the two-line bar at 390
reads as a hierarchy at both themes with «دفع» the heaviest thing in it, the shortage sentence keeps
both brackets and its units on one line at 390, and the cart-bottom pair clears the bar by 146px
with the line total 186px clear.

**Final commit for round 6: 2a2bfc92.** The tree does not move after this without saying so.

## Round 6: failed, not kept (council preferred the incumbent)

| judge | speed | numbers | recovery | small | targets | keyboard | overall | picked    |
| ----- | ----- | ------- | -------- | ----- | ------- | -------- | ------- | --------- |
| A     | 9     | 9       | 8        | 8     | 8       | 9        | 8       | candidate |
| B     | 8     | 8       | 7        | 7     | 9       | 8        | 7       | incumbent |
| C     | 8     | 7       | 5        | 7     | 8       | 9        | 7       | incumbent |

Two of three would ship the incumbent, nobody scored 9, and C's recovery at 5 is the
largest single-criterion drop of the night. **By the skill's rule the round is not kept.**

Two findings decided it and both are regressions rather than design disagreements:
the e-invoice notice is missing from all 18 candidate frames and present in all 16
incumbent ones, and «خفض إلى المتاح» was dropped from the alternatives panel. Those are
restored as regression fixes, each commit naming the incumbent frame it restores.

**Everything else in this round is unclaimed** - the two-line bar, the targets work,
focus-on-open, the overlap fixes, the in-flow panel. None of it is kept on the strength
of round 6, because the council did not prefer the version that carried them. Round 7
captures them again and scores them again, and **if the council still prefers the
incumbent, the tree reverts to the incumbent's.**

### The manifest was wrong in a way that cost a high-severity finding

The `notice` line said the e-invoice notice was "dismissed", which the brief forbids,
and the `measured` block described a quantity-7 discounted cart that no frame showed.
A judge caught both. **A manifest that describes a state the brief forbids is worse than
no manifest, because we read it instead of the frames.** Both are generated from the
captured cart from round 7 on, never written by hand.

### One dot carries the whole word, and we set it at the smallest size on the screen

Three readers, two strings, one night:

- «بلا مكان» at 12px read as «يل مكان» by judge C and by this lane.
- «قرص» at 11px read as «فرص» by judge B and by the owner; judge C read it correctly.
  The source is right in both cases (`catalog.level_tablet` = «قرص», `pos.shelf_none`).
  **At 11px an Arabic-Indic digit and an ellipsis are the same dots, and a single
  diacritic carries the meaning of the word. Any string where one dot changes the word
  does not go at the smallest size on the screen.**
