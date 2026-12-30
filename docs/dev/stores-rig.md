# The stores rig: a licensed, seeded shelf you can shoot as three roles

Written because five real-route frames were blocked or faked in one night for want of a licence,
and because the rig that solved it lived in `/tmp` and died with its sandbox. Everything here is
re-runnable from a fresh clone.

Two pieces:

- `apps/api/scripts/dev_seed_stores_rig.py` - starts the API if it is down, bootstraps a branch
  and an owner, creates a cashier / pharmacist / branch manager, seeds three medicines with
  past-date lots, presses the sweep once as the owner, and writes every session's cookies to
  `/tmp/rig-tokens.json`.
- this page - the licence, which is the part that blocks everybody.

## 1. The licence, in five commands

The vendor key is in the vault, not in the repo and not on the machine.

```sh
# 1. the key material: NOT a PEM. 124 base64 chars that decode to a 92-byte PLKEY1 blob.
tools vault write-file --name 'PharmaOS vendor licence signing key (kid 2b5c2c97)' --key password
tools vault write-file --name 'PharmaOS vendor licence signing key passphrase (kid 2b5c2c97)' --key password
mkdir -p ~/.pharmaos-vendor && base64 -d <key file the vault returned> > ~/.pharmaos-vendor/license-signing.key
chmod 600 ~/.pharmaos-vendor/license-signing.key
head -c 6 ~/.pharmaos-vendor/license-signing.key   # must print PLKEY1

# 2. the CLI in ITS OWN venv: it pins cryptography 49, the API venv has 50, and one venv cannot
#    serve both.
uv venv /tmp/licvenv && uv pip install --python /tmp/licvenv/bin/python -e tools/license-cli

# 3. the device's HWID, without a running server
PYTHONPATH=apps/api/src /tmp/apivenv/bin/python -c \
  "from pharmaos_api.licensing.hwid import compute_hwid; print(compute_hwid())"

# 4. issue. The passphrase goes through the environment: getpass raises EOFError in a sandbox.
PHARMAOS_LICENSE_PASSPHRASE="$(cat <passphrase file the vault returned>)" \
  /tmp/licvenv/bin/pharmaos-license issue --customer "PharmaOS rehearsal" \
  --hwid PHAR-.... --preset annual --out /tmp/device.license

# 5. serve and activate
cd apps/api
setsid nohup env PYTHONPATH=src \
  DATABASE_URL="postgresql+asyncpg://postgres:pass@127.0.0.1:55444/pharmaos_rig" \
  PHARMAOS_CHAIN_WRITER_URL="postgresql+asyncpg://postgres:pass@127.0.0.1:55444/pharmaos_rig" \
  PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 PHARMAOS_DATA_DIR=/tmp/rigdata \
  /tmp/apivenv/bin/python scripts/dev_server.py --port 8000 > /tmp/api.log 2>&1 &
curl -X POST http://127.0.0.1:8000/api/v1/license/activate \
  -H 'Content-Type: application/octet-stream' --data-binary @/tmp/device.license
```

`status: active` is the answer you want. `needs_activation: true` means the licence verified but
was not accepted; `E-LIC-007` means the process does not trust the key that signed it.

Two licence facts that cost hours, and both are about the DATABASE rather than the licence:

- **A stale tamper flag in the QA database traps every activation.** Activation answers `tamper`
  because the database carries a flag from earlier experiments, not because the licence is bad. A
  rig that reuses a QA database has to expect this; the licence section above is the setup step that
  clears it.
- **Do not clear it with an UPDATE.** A hand `UPDATE license_state` is refused with `E-LIC-006`,
  because the edit breaks the hash chain the product verifies on every read. The healing path is a
  higher-numbered licence issued through `pharmaos-license` and activated through
  `POST /api/v1/license/activate` - the product's own endpoints, not SQL.

### The trap that costs the most time

Activation answers a bare `E-SYS-001` until `PHARMAOS_CHAIN_WRITER_URL` is set. The serving process
is not allowed to write the licence clock it is audited by, so the append runs as a chain-writer
login; on a sandbox no OS keyring means role provisioning was skipped, so that login does not exist
and the append has nowhere to go. On a real install the credential comes from migrate-time
provisioning and this variable is not needed.

## 2. The first-login change, which is the step that stopped the first real shoot

The product refuses every route but three while an account still holds a password an administrator
set: `deps.get_current_user` answers 403 `E-AUTH-007` for anything that is not `GET /auth/me`,
`POST /auth/password/change` or sign-out. Four facts, each measured against a running API on
31 Dec 2026, because the first three were guessed wrong first:

- **It applies to the OWNER, and to an account an administrator has reset - not to the roles.**
  `bootstrap-admin` creates the owner with `password_change_required = true` (`cli.py`), and
  `reset_user_password` sets it again (`users_admin_service.py`). A user created through
  `POST /api/v1/users` does NOT get it: the rig's three roles sign in and work with no change at
  all. The symptom that looked like "the roles are broken" was the owner's own `POST /users` being
  refused, so the three roles were never created in the first place.
- **Read the flag; do not infer it from a status code.** The sign-in answer and `GET /auth/me` both
  carry `password_change_required`. `/auth/me` answering 200 means the route is allowed while the
  flag is set, which is exactly why an earlier version of the rig read that 200 as "nothing to do"
  and then had every real call refused.
- **The change endpoint always changes.** It refuses a new password equal to the current one
  (422, "The new password must be different from the current one"), so a rig that calls it
  unconditionally walks the account to a new string on every run - `Passw0rd!2026-own`, then
  `Passw0rd!2026-own-<timestamp>` - and the run after that cannot log in. Two accounts in a QA
  database were left in exactly that state tonight.
- **There is no half-finished state to resume into.** `auth_service.change_password` writes the
  hash and clears the flag in one unit on one session, so "flag set with the final password already
  in place" is not a state the database can be in. A comment claiming otherwise sent a later run
  hunting for a password that never existed.

The rig therefore reads the flag from the sign-in answer (`/auth/me` as the fallback) and attempts
the change only while it is true, which makes the step idempotent: run it twice and the second run
logs in, reads false, and changes nothing.

### The login limiter counts successes

`LoginRateLimitMiddleware` allows `login_rate_limit_per_minute` (5 by default) `POST
/api/v1/auth/login` calls inside a 60-second window, and it spends a slot on every attempt that
reaches the route - a successful sign-in costs one exactly like a wrong password. Four accounts plus
one retry each is seven, so the fourth account is answered 429 "Too many login attempts" although
nothing was ever guessed wrong. `dev_seed_stores_rig.py` paces itself under the limit and remembers
its attempts in `/tmp/rig-logins.json` so the window is respected across runs; a 429 that still
happens (another process on the box shares the bucket) is waited out once, not fatal.

## 3. The shelf

```sh
cd apps/api
DATABASE_URL="postgresql+asyncpg://postgres:pass@127.0.0.1:55444/pharmaos_rig" \
  PHARMAOS_ENV=development PYTHONPATH=src \
  /tmp/apivenv/bin/python scripts/dev_seed_stores_rig.py
```

### Apply the migrations to the database you seeded, not only to the one you serve

The seeder reads `maintenance_runs`, and the run-record tests read it too: on a QA database that
has not had `supabase/migrations/20261220000900_maintenance_runs.sql` applied, they fail with
`UndefinedTableError` - which reads as a broken patch and is not one. Apply the migrations to the
database first (`apps/api/scripts/gate-api-migrate.py <dsn> <repo>`), or the error will send you
looking in the code for a table the database simply does not have yet.

The rig keeps two files under `/tmp` so a second run costs one login per account and no password
guessing: `/tmp/rig-state.json` (the password each account was last left on) and
`/tmp/rig-logins.json` (the login attempts still inside the limiter's window). Delete either one and
the rig still works - it just spends a candidate or a slot rediscovering what it knew.

`PHARMAOS_ENV=development` is not optional: the CLI refuses `DATABASE_URL` on what it calls a
production device, and `scripts/dev_server.py` is the only entrypoint that trusts the development
keys. The script clears its own rows first (by the batch prefixes and trade names it writes), so a
second run seeds the same shelf rather than two of everything.

## 4. The frames

```sh
cd apps/web
export REAL_COMMIT=$(git rev-parse HEAD) REAL_TREE=$(git rev-parse HEAD^{tree}) \
       REAL_BUILD=$(cat .next/BUILD_ID)
export REAL_ACCESS_TOKEN=$(python3 -c "import json;print(json.load(open('/tmp/rig-tokens.json'))['cashier']['access'])")
export REAL_CSRF=$(python3 -c "import json;print(json.load(open('/tmp/rig-tokens.json'))['cashier']['csrf'])")
node harness/real-route.mjs '/inventory?tab=expiry' --widths 1440x1000:desktop \
  --themes light --tag cashier-expiry --out /downloads --settle 1200
```

Swap `cashier` for `pharmacist`, `branch_manager` or `owner` for the other roles. The inventory page
reads `?tab=expiry` and `?window=expired` from the URL, so a sub-tab is addressable without a click
step.

**The login cookies do not survive an API restart.** A capture then lands on `/login` and writes a
perfectly good-looking frame of the wrong page; re-mint the four sessions (one `POST /api/v1/auth/login`
per role) before shooting. What catches it is that `real-route.mjs` prints the path it ended on in the
sidecar - read `path` and `h1`, not the filename. The first guess is usually "the rig is broken"; the
right one is "my session expired".

Three things that cost minutes each:

- **`next build` needs `PHARMAOS_API_INTERNAL_URL`**, or the API routes bake in the wrong host and
  every screen answers with a fetch error.
- **`pkill -f dev_server.py` matches your own shell command** and kills the call. Kill by port
  instead.
- **A server already bound to 3100 keeps serving its own build**, so a frame can come from the
  previous commit. `harness/real-route.mjs` starts and stops its own server; do not leave one behind.
