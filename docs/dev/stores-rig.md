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

### The trap that costs the most time

Activation answers a bare `E-SYS-001` until `PHARMAOS_CHAIN_WRITER_URL` is set. The serving process
is not allowed to write the licence clock it is audited by, so the append runs as a chain-writer
login; on a sandbox no OS keyring means role provisioning was skipped, so that login does not exist
and the append has nowhere to go. On a real install the credential comes from migrate-time
provisioning and this variable is not needed.

## 2. The shelf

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

`PHARMAOS_ENV=development` is not optional: the CLI refuses `DATABASE_URL` on what it calls a
production device, and `scripts/dev_server.py` is the only entrypoint that trusts the development
keys. The script clears its own rows first (by the batch prefixes and trade names it writes), so a
second run seeds the same shelf rather than two of everything.

## 3. The frames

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
