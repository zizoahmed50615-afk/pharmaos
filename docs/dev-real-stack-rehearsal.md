# A real stack in the sandbox: PostgreSQL, the API, the web app, Chrome

Written 19 Dec 2026 by the settings lane after spending a night on the steps below. Every command here
was run, in this order, on a Linux sandbox with no database server, no Docker and Python 3.10 on the
system. **Nine lanes have been blocked on "the sandbox has no database". It does, if you install it the
way this file says.**

The four traps are marked **TRAP** because each one costs more than all the other steps together.

## 1. PostgreSQL server binaries come from npm, not from the system packages

```bash
mkdir -p /tmp/pgnpm && cd /tmp/pgnpm && npm init -y
npm install @embedded-postgres/linux-x64
export PGBIN=/tmp/pgnpm/node_modules/@embedded-postgres/linux-x64/native/bin
```

`/usr/lib/postgresql/14/bin` on this image has **client tools only** (`psql`, `createdb`, `pg_dump`) and
no `initdb`, `postgres` or `pg_ctl`. `which initdb` finding nothing does not mean no PostgreSQL is
available; it means the server half is not installed.

**TRAP 1 - the cluster must be UTF8.** The default cluster comes out `SQL_ASCII`, and migration
`20261210001200_arabic_search_variants` dies with
`ERROR: conversion between UTF8 and SQL_ASCII is not supported`. Arabic text is not an edge case here.

```bash
$PGBIN/initdb -D /tmp/pgdata -U postgres --auth=trust -E UTF8 --locale=C.UTF-8
$PGBIN/pg_ctl -D /tmp/pgdata -o "-p 55432 -k /tmp -c listen_addresses=127.0.0.1" -l /tmp/pg.log start
createdb -h 127.0.0.1 -p 55432 -U postgres -E UTF8 -T template0 pharmaos_rehearsal
```

`pg_ctl` daemonises, so the cluster survives the end of a shell call; a plain `cmd &` does not, and the
sandbox kills it when the call returns. Same for the API and the web server: start them with
`setsid nohup ... &`.

## 2. Migrations

```bash
DATABASE_URL="postgresql://postgres@127.0.0.1:55432/pharmaos_rehearsal" \
  bash packages/db/scripts/apply-migrations.sh
```

155 migrations plus the `rbac_seed`. It is idempotent: a rerun applies only what is missing, which is what
makes a failed run resumable.

## 3. The API

```bash
cd apps/api
uv venv --python 3.12 /tmp/apivenv            # uv is at /usr/local/bin/uv; it downloads 3.12.16
uv pip install --python /tmp/apivenv/bin/python -r requirements.lock
```

**TRAP 2 - the API refuses every licence call without the rehearsal key, and `dev_rehearsal.py` does not
serve.** That script only prints the ring it would trust; it exits. A development _server_ needs the same
merge done in the process that serves:

```python
# /tmp/run_api.py
import sys
sys.path.insert(0, "/path/to/apps/api/src")
sys.path.insert(0, "/path/to/apps/api/devtools")
from dev_keys import trust_rehearsal_key
import pharmaos_api.licensing.vendor_key as vk
vk.VENDOR_LICENSE_PUBLIC_KEYS.update(trust_rehearsal_key(dict(vk.VENDOR_LICENSE_PUBLIC_KEYS)))
import uvicorn
uvicorn.run("pharmaos_api.main:app", host="127.0.0.1", port=8000)
```

Run it with `PHARMAOS_ENV=development PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1`. Without both, every
licence endpoint answers `E-LIC-007` (`vendor_key_not_baked` for the map, a RuntimeError for the flag), and
`/system/setup-status` answers 503 rather than telling you why.

**TRAP 3 - `PHARMAOS_CHAIN_WRITER_URL`.** The chain writer resolves its own URL and lands on a database
named `pharmaos` that does not exist. Licence activation then fails as an **unclassified `E-SYS-001`**,
which reads like a bug in the licence code and is a connection string:

```bash
export PHARMAOS_CHAIN_WRITER_URL="postgresql+asyncpg://postgres@127.0.0.1:55432/pharmaos_rehearsal"
```

## 4. A licence, because nothing signs in without one

`/license/status` gives the device's `hwid`. Issue a licence against it with the vendor key from the
vault - the key entry's value is a base64 PLKEY1 file, the passphrase is its own entry:

```bash
base64 -d "$(vault path for the signing key)" > /tmp/issuer.key && chmod 600 /tmp/issuer.key
export PHARMAOS_LICENSE_PASSPHRASE="$(cat "$(vault path for the passphrase)")"
PYTHONPATH=tools/license-cli/src python -m pharmaos_license_cli \
  --key-file /tmp/issuer.key --ledger /tmp/ledger.jsonl \
  issue --customer "Rehearsal" --hwid PHAR-....  --preset annual --out /tmp/dev.license

curl -X POST http://127.0.0.1:8000/api/v1/license/activate \
  -H 'Content-Type: application/octet-stream' --data-binary @/tmp/dev.license
```

`{"status":"active","days_left":364}` is the answer you want. Until then `setup-status` is `E-LIC-001`.

## 5. Users, if you do not want to walk the setup wizard

Insert them with the API's own hasher so the password policy and the argon2 parameters match:

```python
from pharmaos_api.security.passwords import hash_password   # with PYTHONPATH=apps/api/src
# insert into users (username, full_name, password_hash, role_id) - role ids come from the rbac_seed
# and link them to a branch in user_branches, or the till has nothing to sell from
```

Log in with `POST /api/v1/auth/login`; the response sets `access`, `refresh` and a `csrf` cookie, and every
mutating call needs that cookie echoed in an **`X-CSRF-Token`** header.

## 6. The web app

```bash
cd apps/web && pnpm exec next start -p 3100
```

**TRAP 4 - the API rewrite is baked at BUILD time.** `next.config.ts` reads
`PHARMAOS_API_INTERNAL_URL` inside `rewrites()`, which runs when the app is built, not when it starts.
Build without it and the app proxies `/api/v1/*` to `127.0.0.1:8000` whatever you pass to `next start` -
and a wrong port shows up as the product's own boot screen, **«تعذر تشغيل النظام»**, with no error that
names the API. Either run the API on 8000, or rebuild with the variable set.

`next start` also warns that it does not support `output: standalone`; it still serves, and the warning is
not the cause of anything.

## 7. Chrome, for frames

```bash
setsid nohup /usr/bin/google-chrome-stable --headless=new --disable-gpu --no-sandbox \
  --remote-debugging-port=9222 --user-data-dir=/tmp/chrome-profile about:blank &
```

Drive it over CDP with `fetch('http://127.0.0.1:9222/json/list')` and Node 22's global `WebSocket`; no
puppeteer needed. Two things that are easy to get wrong:

- **Sign in through the real form.** Setting `input.value` directly does not reach React; set it through
  the prototype's value setter and dispatch an `input` event, then `form.requestSubmit()`.
- **`Page.captureScreenshot` captures the viewport, and `captureBeyondViewport` does not help when the
  app scrolls inside its own container** - the document's content size is the viewport's. For a section
  below the fold, `scrollIntoView` it and shoot a second frame.

The theme is `localStorage['pharmaos.theme']` (`light` | `dark` | `system`), set it before navigating.

## What this buys

A cashier session that can be driven end to end against real data: a sale, a receipt, a licence state, a
permission refusal that is a real 403 rather than a mock. Every claim that a lane has so far had to make
from a render test can be made from a running product instead.
