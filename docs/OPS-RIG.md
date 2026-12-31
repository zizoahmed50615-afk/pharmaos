# OPS rig (real PostgreSQL 17, ICU ar-EG) on this machine

Nothing in this file touches the repo; it is the environment the four journeys are run in.

## 1. PostgreSQL 17 (debian build, extracted, no root)

    cd /workspace/repo && bash apps/api/scripts/provision-gate-postgres.sh extract /tmp/pgb17

The debian build has /usr/share/postgresql/17 and /usr/lib/postgresql/17/lib compiled in, and
/tmp is not writable at those paths, so they are provided by a mount namespace per command:

* /workspace/pgns.py  - bind-mounts the mirrors, sets LD_LIBRARY_PATH/PATH, execs the command
* /workspace/pgns.sh  - unshare --user --map-user=1000 --map-group=1000 --keep-caps --mount

Mirrors: /tmp/pgsys/share/postgresql (system 14 + our 17), /tmp/pgsys/lib/postgresql (same),
/tmp/pgsys/usrlib (libpq 19 from the pgdg libpq5 deb, because psql 17 needs libpq >= 17 and the
system one is 14).

Cluster (already created, port 55444, listen 127.0.0.1):

    /workspace/pgns.sh pg_ctl -D /tmp/pgdata -o "-p 55444 -k /tmp -c listen_addresses=127.0.0.1" -l /tmp/pg.log start

initdb flags used: --auth=trust --locale-provider=icu --icu-locale=ar-EG --locale=C.UTF-8 -E UTF8

## 2. Python

/workspace/venv (python 3.12.16, uv): `uv pip install -r apps/api/requirements-dev.lock` then
`uv pip install --no-deps -e apps/api`.

## 3. Database

    cd /workspace/repo && PYTHON=/workspace/venv/bin/python PHARMAOS_ENV=test \
      PHARMAOS_DATA_DIR=/workspace/qa-data PYTHON_KEYRING_BACKEND=keyring.backends.fail.Keyring \
      /workspace/pgns.sh bash apps/api/scripts/reset-test-db.sh pharmaos_qa_main 127.0.0.1 55444

Result: 262 migrations applied, locale read back UTF8 | C.UTF-8 | provider i | ar-EG.

## 4. Running the suite

    cd /workspace/repo/apps/api
    export TEST_DATABASE_URL=postgresql://postgres:pass@127.0.0.1:55444/pharmaos_qa_main \
           PHARMAOS_ENV=test PHARMAOS_DATA_DIR=/workspace/qa-data \
           PYTHON_KEYRING_BACKEND=keyring.backends.fail.Keyring PYTHONPATH=/workspace/repo/apps/api/src
    /workspace/venv/bin/python -m pytest tests/<file> -q -p no:cacheprovider

Keep each pytest invocation under ~110 s of wall clock per bash call; a file takes 30-60 s to
start plus ~2 s per test.

## 5. Runs made (logs kept in /tmp, not durable)

    /tmp/j1.log  test_critical_path_journey.py                                   2 passed, 43.6 s
    /tmp/j2.log  pos_api, payment_methods_wallet_transfer, returns_m7,
                 returns_condition, sale_idempotency_required, exchange_w2       69 passed, 44.4 s
    /tmp/j3.log  purchases_m1, purchases_po_m2, purchase_receive_guards,
                 purchase_settlement, drawer_one_till_and_close_retry            41 passed, 34.1 s
    /tmp/j4.log  split_payments_w2 (+ 3 report files started, cut at 120 s)      18 passed, 61.8 s

## 6. Two things that fail in a way that looks like a broken test

**The URL must be plain `postgresql://`.** `TEST_DATABASE_URL=postgresql+asyncpg://...` is accepted
by the API's own session factory and rejected by the suite-lock thread, which reads the URL as a
plain libpq DSN. What a reader sees is not a URL error: it is `the QA database did not answer within
20s`, on every test in the file, which reads as a dead database rather than a malformed DSN.

**The cluster must be migrated before the suite runs.** A cluster that was started and never
migrated is EMPTY, and every test that touches a table errors on the first statement. Run
`qa-cluster.sh migrate` (262 migrations) after every `qa-cluster.sh start`, and again after any
sandbox restart - the data directory comes back, the schema does not always. A run that reports
every test erroring at its first query is this, not the code.
