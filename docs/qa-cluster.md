# The QA database on this box

Three lanes spent a night standing up their own PostgreSQL because the migrations would not
apply, and the missing piece was not the server - it was the contrib extensions. This is the one
cluster, how to take a database from it, and what it cannot do. Written 19 Dec 2026, when the
same wall had been hit three times.

## What exists

- **Server**: PostgreSQL 17, binaries in `/tmp/pg17/bin` (`initdb`, `pg_ctl`, `postgres`).
- **Data directory**: `/tmp/vkpg`. **It is in `/tmp`, so a sandbox reset takes the cluster with
  it** - if `psql` refuses the connection, the server is not running, it is not corrupt.
- **Port 55445**, host `127.0.0.1`, unix socket in `/tmp`, superuser `postgres`, trust auth (no
  password).
- **Extensions available**: `plpgsql`, `pg_trgm`, `fuzzystrmatch`, `pgcrypto`. The last three are
  what the migrations need - `pg_trgm` is not optional, the Arabic search is built on it - and
  they are exactly what a `pgserver` pip distribution does not ship. A server without them is not
  a cheaper server, it is a different product.

## If `/tmp/pg17` is missing, the sandbox reset. Rebuild it - it takes under a minute.

**This is the step that was missing until 19 Dec 2026, and four lanes lost a run to its absence.** A
cluster in `/tmp` does not survive a sandbox reset, and **every lane has its own box**: the cluster is
not shared, so a lane cannot wait for another lane's to come back. Build your own.

The server is one Debian package, extracted without root. It ships contrib - `pg_trgm`,
`fuzzystrmatch` and `pgcrypto` are inside it - which is the whole reason not to use a pip
`pgserver`, whose distribution has no contrib at all and cannot apply these migrations.

```sh
cd /tmp
curl -sL -o pg17.deb \
  "https://apt.postgresql.org/pub/repos/apt/pool/main/p/postgresql-17/postgresql-17_17.11-1.pgdg22.04+2_amd64.deb"
# sha256 4a3db7ad8ebb016e966d5f1cc390782531f4c111fd234daaf766d18d2be885b4
dpkg-deb -x pg17.deb /tmp/pg17root
/tmp/pg17root/usr/lib/postgresql/17/bin/initdb -D /tmp/vkpg -U postgres --auth=trust \
    --encoding=UTF8 --locale=C.UTF-8
```

**`--encoding=UTF8` IS NOT OPTIONAL, and its absence does not look like an encoding problem.**
Measured 21 Dec 2026 on a lane's box: `initdb` without it produced `SQL_ASCII` template databases,
and four `test_support_diagnostics` tests then ERRORED with a UTF8 conversion failure - which reads
like a product defect in diagnostics and is a cluster built in the wrong encoding. With
`--encoding=UTF8 --locale=C.UTF-8` all fourteen pass. If a suite reports conversion errors on text
nobody changed, check `SHOW server_encoding` before reading the traceback.

**Verified end to end on 19 Dec 2026 from an empty box:** download ~19 MB, extract, `initdb`, start, then
`create extension pg_trgm; create extension fuzzystrmatch; create extension pgcrypto;` - all three land,
and the server reports `PostgreSQL 17.11 (Ubuntu 17.11-1.pgdg22.04+2)`.

**The binaries land under `/tmp/pg17root/usr/lib/postgresql/17/bin/` and the extensions under
`/tmp/pg17root/usr/share/postgresql/17/extension/`.** The paths in "Start it" below assume a prefix of
`/tmp/pg17`; either extract there with `dpkg-deb -x pg17.deb /tmp/pg17` (which puts the tree under
`/tmp/pg17/usr/lib/postgresql/17/bin`) or adjust the paths - **what matters is that `pg_ctl -D` points at
the data directory and that `postgres` is found, because the server resolves its own `share/` relative to
its own binary.**

**FOUR THINGS THAT COST THE NEXT LANE A RUN IF THEY ARE NOT SAID** (all four from the accounts lane,
which rebuilt from this recipe in ten seconds and hit them in order):

1. **Put the 17 client first on `PATH`:** `export PATH=/tmp/pg17root/usr/lib/postgresql/17/bin:$PATH`.
   `rebuild-qa-db.sh` calls `psql` and `createdb`, and the system 14 client is what answers otherwise.
2. **`rm -rf /tmp/vkpg` before `initdb`.** `initdb` writes nothing into a directory that already exists,
   and it does not say so - the failure is silent, and the next thing you debug is a migration that is fine.
3. **A sandbox pause kills the server, not the binaries.** `/tmp/pg17root` and `/tmp/vkpg` survive a
   restart, so recovery is `pg_ctl start`, not a 19 MB re-download. Only a full reset takes them.
4. **Pick a port nobody else is on** - 55446 rather than 55445 if a shared cluster ever comes back. A
   port already in use gives a start failure that reads as a broken install.

**And `apps/api` has no virtualenv and no dependencies on a fresh box.** Create one and install as a step
of its own, early: two lanes hit it and one hit it at 60% of a run.

**`psql` 14 on `PATH` runs DDL against this server without complaint, which is enough for migrations.**
`pg_dump` 14 does **not** work against a 17 server - for any backup, restore or upgrade-gate test, take
`postgresql-client-17` from the same pool and put its `bin` first on `PATH`.

## Start it

```sh
/tmp/pg17/bin/pg_ctl -D /tmp/vkpg -l /tmp/vkpg.log \
  -o "-p 55445 -k /tmp -c listen_addresses=127.0.0.1" start
```

Check it is up before blaming anything else:

```sh
psql -h 127.0.0.1 -p 55445 -U postgres -d postgres -Atc 'select 1'
```

## Take a database - one per lane, one cluster

```sh
cd <repo>
PATH=/usr/bin:$PATH bash packages/db/scripts/rebuild-qa-db.sh <database> 55445
```

That script drops, recreates with UTF8 / `C.UTF-8`, applies every migration, and then **reads
back** `_pharmaos_migrations` to prove what it did. It exists because a rebuild once printed
"OK: all migrations applied" against a database it had never touched, and an hour went into a
code defect that did not exist. It also refuses to rebuild one database while
`TEST_DATABASE_URL` names another.

**Do not stand up a second cluster.** One cluster, one database per lane, named after the lane.

Verify what you got:

```sh
psql -h 127.0.0.1 -p 55445 -U postgres -d <database> -Atc \
  "select count(*) from _pharmaos_migrations"
```

**155** as of 19 Dec 2026. A smaller number means the migration run stopped; a database with a
smaller number is worse than no database, because it looks like one.

**A MIGRATION THAT RAISES ON A FRESH DATABASE MEANS REAL DATA; ONE THAT RAISES ON A QA DATABASE MEANS
RESIDUE.** Some migrations open with a pre-check that refuses to guess - the shortage name key counts live
rows whose search keys collide and raises with the groups. A database these tests have written to will
refuse it because the tests left colliding rows behind, and a fresh one passes. **So verify a migration on
a database built by `rebuild-qa-db.sh`, never on one a suite has touched** - and read a raise as the check
working rather than as the migration being broken.

Two are built and idle as of this writing: `pharmaos_qa_lane1` and `pharmaos_qa_tax2023`, both at 155.

## Run the API suite against it

```sh
cd <repo>/apps/api
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55445/<database> \
PHARMAOS_QA_PORT=55445 \
PYTHONPATH=<repo>/apps/api/src \
python -m pytest tests -q
```

- `TEST_DATABASE_URL` is what the application under test connects to.
- `PHARMAOS_QA_PORT` is what the suite's own fixtures connect to.

**Set both.** Setting one is how a suite once measured a database nobody had rebuilt.

A 3.12 interpreter with the API's dependencies already installed is at
`/tmp/env312/bin/python`.

### One red that is not yours: the verdict record lives on a ref

`tests/test_gate_last_green.py::test_a_completed_verdict_exists_within_a_day_on_an_ancestor`
fails on a fresh clone, and the failure is the environment rather than the tree:

    AssertionError: the ref api-gate-record is not in this clone, so the gate's verdict cannot be
    read and this tree's freshness is unknown. Fetch it by name: git fetch --no-tags origin
    +refs/heads/api-gate-record:refs/heads/api-gate-record. There is no in-tree copy to fall back
    to: since 28 Dec 2026 the record lives only on the ref.

Since 28 Dec 2026 the API gate's verdicts live on `api-gate-record` and nowhere in the tree, so the
suite cannot answer "is this tree certified" without that fetch. Do it once per clone:

```sh
git fetch --no-tags origin +refs/heads/api-gate-record:refs/heads/api-gate-record
```

Measured 30 Dec 2026 on 724a1d3: without the fetch the file reads "1 failed, 44 passed, 1 skipped"
over the gate and cutover set; with it, "46 passed in 8.55s". It is written down here because
otherwise every fresh machine diagnoses it from scratch.

### When the gate that found a red cannot see the fix

The API gate sweeps a push only when it touches `supabase/migrations/**`, `apps/api/**`,
`Dockerfile.gate` or its own workflow file. So a red that comes from outside those paths - a
PowerShell script, a fixture, a document the gate's tests read - is fixed by a commit the gate will
never run on, and its certificate stays unreachable until some later push happens to touch
`apps/api`. Do not widen the filter; **dispatch `gate-image.yml` on the sha** instead:

```sh
gh workflow run gate-image.yml --ref main
```

Its first job ends itself in seconds if the sha is no longer the branch tip, so a dispatch costs
nothing when it is not wanted.

### Three checks that had never run anywhere

`check:duplicate-definitions`, `check:test-isolation` and the lint-job step that calls them were
written on a box that could not run them: the lane's Python was 3.10 and the API source uses PEP 695
generics, and that lane has no push credentials. So the first real execution of those three is the CI
lint job on the commit that wired them. If that job is red there, it is the check meeting the tree for
the first time rather than a regression - read its message before assuming either.

## What this box cannot do

- **The client tools on `PATH` are PostgreSQL 14** (`/usr/bin/pg_dump`, `/usr/bin/psql`) and
  there is no 17 client anywhere here - `/tmp/pg17/bin` ships the server only. **20 tests that
  take a backup, restore or upgrade-gate path fail for that reason alone**, with
  `pg_dump 14 cannot work against a PostgreSQL 17 server`. They are not product failures, and
  `tests/test_gate_environment.py` is the test whose whole job is to say so. **A green suite from
  this box is not a green gate; the gate image is a different box.**
- **No DDI dataset is configured** - `ddi_dataset_dir` defaults to empty. The API suite does not
  need one: the tests that exercise the interaction check build their own. A manual stack does:
  `tools/prepare_ddi_runtime.py --source … --destination …`, documented in
  `docs/ddi-release-gate.md`.
- **There is no catalogue seed file**, and inventing one produces a shelf no test has ever seen.
  The API tests create the medicines they need; a manual stack loads a catalogue through the
  workbook import (`apps/api/src/pharmaos_api/catalog_workbook_import.py`).

## Tear down

```sh
psql -h 127.0.0.1 -p 55445 -U postgres -d postgres -c 'drop database <database>'
/tmp/pg17/bin/pg_ctl -D /tmp/vkpg stop
```

## Two traps that cost lanes a night

- **A server already bound to a port keeps serving its own build.** A `BUILD_ID` can name one
  commit while the frame in front of you came from another. Kill the listener before you trust a
  capture.
- **A device's licence clock does not belong in a repo.** The API writes
  `license-state/.license-highwater` relative to the directory it is launched from, so a lane that
  starts the API from the repo root leaves it at the root. `.gitignore` covers that path now, and
  a committed high-water mark is the one artefact that can make a legitimate install's tamper
  check fire on nothing. Check for it before any merge.

## The repository, and the one that looks like it

**`zizoahmed50615-afk/pharmaos` is the working repository.** It is private; the token comes from the
vault. **`mi9092921-alt/pharmaos` is the old public repository**: it has no `integration` branch, and
pushing there, or reading a run from there, is a wasted run rather than a failed one. Two lanes lost
time to this on 21 Dec 2026, so it is written down here rather than remembered.

## One database, one run

An ad-hoc `pytest` session must never be pointed at a database a chunk run is using. Every
test session starts by sweeping connections left idle in a transaction - a connection
holding row locks poisons the next test, so the sweep is right - and the sweep cannot tell
whose connection it is ending. On 21 Dec 2026 a second session on the same database killed
the chunk run's connections mid-test, and four tests in three chunks failed with an
asyncpg connection error that looked like a product defect and was not.

Give an ad-hoc session its own database (create it, migrate it, drop it), or wait for the
chunk run to finish. `apps/api/scripts/run-suite-manifest.sh` says the same thing in its
header, where someone about to run one chunk at a time will read it.

## A sha with no release record, and why (30 Dec 2026)

`f59dad9b01c7f7b0baa76f35ffb0efa0e06254a7` was main, integration and plan-execution for fifteen minutes and
has NO entry on `refs/heads/release-record`. Its own Release record run wrote the record, uploaded it as an
artifact, and then could not publish it: the repository's pre-push hook ran on the publishing `git push` and
refused it, because a runner has no node_modules and no Python toolchain and the hook's gates stage exits 1
there. A dispatch of Release record against that sha failed the same way, for the same reason - the hook is
in that tree.

The hole is left as a hole rather than filled with a hand-written entry. The fix is in the workflow: the
record publish now pushes with `--no-verify`, which is the hook's own documented escape and the right one
here, because a record publish is not a person pushing a tree. A second defect was fixed beside it: any push
failure used to be reported as "the lease was refused", and the failure it actually met was the hook - the
step now reads git's output and only calls a lease mismatch a lease mismatch.
