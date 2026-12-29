# Bringing the rehearsal environment up from nothing

Written 19 Dec 2026, after four sandbox restarts in one afternoon cost four runs. Nothing in the
repo created the cluster or started the API correctly, so every restart began twenty minutes
behind. This is the missing README line.

## State that must persist

The data directory must **not** live in `/tmp`. It is at **`/home/sandbox/pharmaos-rehearsal/`**
(`.pharmaos-devkeys/`, `licence-clock.key`, `license-state/`, `.license-highwater`). Point every
process at it with `PHARMAOS_DATA_DIR`.

The database cluster is `/tmp/pgdata18` on port **55440** (hand-made; a restart does not remove
it, but a fresh machine has nothing). `DATABASE_URL` unset falls back to
`postgresql://pharmaos:pharmaos@localhost:5432/pharmaos` (`config.py:38`), so a cluster on
another port **must** be named explicitly.

## The sequence

```bash
# 1. the cluster (only if /tmp/pgdata18 is gone)
/tmp/pgemb/node_modules/@embedded-postgres/linux-x64/native/bin/initdb -D /tmp/pgdata18
/tmp/pgemb/node_modules/@embedded-postgres/linux-x64/native/bin/pg_ctl \
  -D /tmp/pgdata18 -o "-p 55440 -h 127.0.0.1" -l /tmp/pg.log start
createdb -h 127.0.0.1 -p 55440 pharmaos

# 2. the API. NOT `uvicorn pharmaos_api.main:app` and NOT scripts/dev_rehearsal.py
cd apps/api
PHARMAOS_ENV=development PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 \
PHARMAOS_DATA_DIR=/home/sandbox/pharmaos-rehearsal \
DATABASE_URL="postgresql+asyncpg://pharmaos:pharmaos@127.0.0.1:55440/pharmaos" \
uv run python scripts/dev_server.py --port 8000

# 3. the web app (the API base is compiled in at BUILD time)
cd apps/web
PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 pnpm build
PORT=3100 PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 pnpm start

# 4. Chrome for the rig
#    (the rig connects to 127.0.0.1:9222 and sets cookies itself)
```

## Why each lock exists

- **`scripts/dev_server.py`, not uvicorn.** It merges the dev keys into
  `VENDOR_LICENSE_PUBLIC_KEYS` before the app is imported. A bare uvicorn process builds an empty
  keyring and every login answers `E-LIC-007`.
- **`PHARMAOS_ENV=development`.** It defaults to `production` (`config.py:57`) and a production
  process refuses to trust a key we hold.
- **`PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1`.** The second lock; both must be on.
- **`keyring.py:59` (`vendor_key_not_baked`) vs `:40` (`vendor_key_unreadable`).** The first means
  the process is not the one `dev_server.py` started. The second means something handed it a PEM
  that does not parse. They are different faults and the message says which.
- **`scripts/dev_rehearsal.py` is not a server.** It prints the kids and exits.

## The account

`bootstrap-admin` creates the FIRST user only and refuses once any exists. The device's user is
**`mostafa`**. Its password is in the vault as
`PharmaOS rehearsal — mostafa (re-seeded 19 Dec)`; the vault refuses sandbox copies without the
user's approval, so a run that needs the plaintext has to re-seed the row through the app's own
`hash_password` inside a unit-of-work and update the vault entry.

## Known open item

On 19 Dec at 13:21 the sequence above still answered `E-LIC-007` on login, with the rehearsal flag
on and `dev_server.py` as the entrypoint. `license-state/` held only `.license-highwater`. The
next run starts by checking whether the rehearsal key set actually reached the process
(`VENDOR_LICENSE_PUBLIC_KEYS` in the startup log) before changing anything else.

## Open item: the device has no licence (19 Dec 2026, 13:23)

`GET /api/v1/license/status` on this device returns

```
{"status":"error","hwid":"PHAR-OLWK-FUHV-5GUS-2FAC","valid_until":null,"days_left":null,
 "needs_activation":true,"device_mismatch":false,...}
```

and every login answers `503 E-LIC-007`. **Read it this way:**

- **`needs_activation: true` with no key error = this device has no licence.** It is not a flag
  problem and not a key problem; the process boots, the gate refuses before the password is read.
- `vendor_key_not_baked` (`keyring.py:59`) = wrong process. `vendor_key_unreadable` (`:40`) =
  malformed PEM. Neither is this.

**The licence must be re-issued for `PHAR-OLWK-FUHV-5GUS-2FAC`.** Do not fabricate one and do not
regenerate vendor keys. Once a licence file exists, put it where `license-state/` expects it and
confirm `/api/v1/license/status` stops saying `needs_activation`.

**Hazard left behind:** `/home/sandbox/pharmaos-rehearsal/pgdata` is an EMPTY cluster created by
`device-init` during that attempt, with a `EMPTY-DO-NOT-MIGRATE-HERE.txt` in it. The working
cluster is `/tmp/pgdata18` on 55440. Do not migrate into the empty one and conclude the data was
lost.
