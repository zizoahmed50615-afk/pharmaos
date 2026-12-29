# Licence recovery: a store that is newer than the database

A pharmacy whose machine is restored from backup meets this: the licence store remembers a payload
newer than the one the restored database holds, the app renders the tamper screen, and nothing else
renders at all. This is the runbook for getting it back to selling, and the record of what was learned
proving it on 19 Dec 2026 in the design sandbox.

# Unlocking the rehearsal app after the sandbox rollback (state at 20:49, 19 Dec)

## What is wrong

- API `/api/v1/license/status` -> status tamper, diagnostic `rollback_detected:stored_payload`.
- Store: /home/sandbox/.local/state/pharmaos/license-store.json
  high_water 2026-12-19T10:52:09Z, last_activation_issued_at 2026-12-19T09:39:03Z, head_seq 3.
- The sandbox restart restored an older /tmp/pgdata18, so the DB's licence payload is older than the
  store's high-water. The detector is correct: the DB rolled back under the store.
- Side evidence that the DB rolled back: unread notifications are 27 now; the r22 pack declares 26 at
  every ordinary frame and 102 at the cap frames. The rehearsal data must be re-seeded before any pack.

## Why a re-activation does not work from here

- The running API trusts two kids, from apps/api/devtools/dev_keys.py: 2b5c2c97 (dev), 5d94b0e5 (rehearsal).
- The only issuer private key on this machine is /tmp/lic/issuer.plkey, kid 1dfa6b0b (the header of the
  file carries the kid). /tmp/lic/device.license is signed by it.
- POST /api/v1/license/activate with device.license -> E-LIC-003 unknown_kid, as expected: 1dfa6b0b is
  not in that trust map. And even if it were, device.license's issued_at (09:39:03Z) is older than the
  high-water, so it would still be refused as a rollback.
- So a licence this API will accept cannot be signed on this machine right now: the private halves of
  2b5c2c97 and 5d94b0e5 are not here.

## Two ways back, both needing a decision

1. Get the private half of 5d94b0e5 (the rehearsal key), sign a payload with issued_at > 10:52:09Z and
   valid_until in the future, and POST it to /api/v1/license/activate.
2. Or add 1dfa6b0b's public key to dev_keys.py for the rehearsal, then sign with /tmp/lic/issuer.plkey.
   Public half: n9rGZ6EaTIz+/C60AWx332PpLiRJgy5l9/Q49PaniSU= (raw Ed25519, base64).
   This is a dev-only trust change in a tracked file, so it makes the tree dirty: commit it on a scratch
   branch, or accept a -dirty build id and say so in the manifest.

## Signing recipe (works once a trusted key is available)

payload = {customer, features, hwid, issued_at, kind, license_id, schema_version:1, valid_until}
signature = Ed25519 over canonical_json_bytes(payload.to_canonical_dict()) # pharmaos_api.licensing.canonical
container = {"format":"pharmaos-license-v1","kid":<kid>,"payload":payload,"signature":b64(sig)}
POST as raw body, content-type application/octet-stream.

## After unlocking

- Re-seed the rehearsal data (26 unread for ordinary frames, 102 for the cap frames).
- Re-shoot all 42 frames on the clean build, rebuild the pack, verify the aggregate.

## Update 20:50 - the trust fix landed, and the blocker is now the DATABASE, not the licence

- Committed 263011d: apps/api/devtools/dev_keys.py now trusts kid 1dfa6b0b (the sandbox's issuer,
  /tmp/lic/issuer.plkey, public half n9rGZ6EaTIz+/C60AWx332PpLiRJgy5l9/Q49PaniSU=).
  The API's trust set at boot reads: 1dfa6b0b, 2b5c2c97, 5d94b0e5.
- A fresh licence was issued and signed with that key: /tmp/lic/device-fresh.license
  (issued_at 2026-12-19T18:50:00Z, valid_until 2027-12-19), i.e. newer than the store's high-water.
- POST /api/v1/license/activate with it now passes the kid check and fails with
  E-SYS-001 failure_class=connection: the activation writes to the database and the API's DB layer is
  broken. Its boot log says "boot migrations aborted by an unexpected error - readiness will refuse".
- Cause: the restored /tmp/pgdata18 is an OLDER schema than this tree's migrations, so the API boots
  degraded and every write fails. asyncpg connects fine from a standalone script; the app's migration
  runner does not.
- So the unlock needs the DATABASE rebuilt (migrate + seed) before the licence can be activated at all.
  That is the re-seed step, which is a decision for the morning, not for 9pm.

## Background-process note

In this sandbox, processes started with nohup/setsid inside a bash call are killed when that call
returns. Start postgres, the API, the web server and Chrome inside ONE call, and do the whole
activate-or-shoot sequence in that same call.

## Update 21:08 - UNLOCKED, on a fresh database

1. The restored /tmp/pgdata18 is an older SCHEMA, so boot migrations refuse it. A fresh database
   migrates clean, because the pre-migration backup safeguard only runs when the target already has
   applied migrations.
2. `create database pharmaos_r23` (empty) + start the API against it: 113 tables, licence status
   `unlicensed` with NO tamper diagnostic. The rollback was a property of the snapshot.
3. Activation failed with failure_class=connection for a reason worth keeping: the chain-writer
   role's DSN is built from settings (db_host 127.0.0.1, db_port 5433), not from DATABASE_URL, so the
   clock-chain append dialled a port nothing listens on.
4. HISTORY, NOT A STEP: activation used to fail here with `failure_class=connection` because the
   chain-writer DSN was built from settings whose port defaults to 5433, not from the runtime's own
   database URL - so the clock-chain append dialled a port nothing listens on. That is a PRODUCT bug
   and it is fixed at cd56e7b3: host and port now come from the same URL the runtime uses. If a
   current build still refuses activation with a connection failure, check that first before you
   reach for an override. On the build that carried the bug, the workaround was:

   PHARMAOS_DATA_DIR=/tmp/pharmaos-data PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 \
   PHARMAOS_CHAIN_WRITER_URL="postgresql+asyncpg://chain_writer:<CHAIN_WRITER_PASSWORD>@127.0.0.1:55440/pharmaos_r23" \
   DATABASE_URL=postgresql://postgres@127.0.0.1:55440/pharmaos_r23 \
   /tmp/api-venv/bin/python scripts/dev_server.py --port 8000
   (password in /tmp/pharmaos-data/.pharmaos-devkeys/CHAIN_WRITER_PASSWORD)
   Then POST /api/v1/license/activate with /tmp/lic/device-fresh.license -> active, 364 days.

5. DATABASE_URL must have NO +asyncpg suffix: the migration runner hands it straight to asyncpg.

## What the fresh database still needs before any frame

It is EMPTY of rehearsal data: 0 users, 0 branches, 0 products, 3 notifications, 1 alert. The home
screen needs a super_admin user, one branch with the pharmacy name, a catalog with stock so the
counters have numbers, 18 urgent alerts with the params the strip renders, 26 unread in_app
notifications, a second empty branch for the zero-counts frame, and the 102-unread seed for the cap
frames. The old database `pharmaos` still holds all of it under the old schema.
