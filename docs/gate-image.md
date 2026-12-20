# The gate image

`apps/api/scripts/gate-api.sh` builds its own PostgreSQL cluster, migrates it from this
tree, and runs the API suite in chunks. It assumed an environment and said so in a
comment: a PostgreSQL 17 with ICU at `/tmp/pgb17/bin`, client tools of the same major,
and (for the nightly backup task) celery. On 2026-12-16 that assumption failed three
ways at once, and ten tests plus one that was only ever read were the symptom:

| what was missing                             | what it broke                                                                                          |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| a PostgreSQL build with ICU                  | 4 tests in `test_backup_restore_cluster.py`: initdb refused `--locale-provider=icu --icu-locale=ar-EG` |
| `pg_dump`/`pg_restore` of the server's major | 6 tests in `test_backup.py`: "server version: 17.11; pg_dump version: 14.25"                           |
| celery (the `cloud` extra)                   | the nightly backup task could only be read from source, never executed                                 |

A gate whose environment lives in a comment is the same defect as a rule that checks the
shape of a thing instead of the thing. So the environment is now in the tree, as
`Dockerfile.gate`.

## Build and run

```
docker build -f Dockerfile.gate -t pharmaos-gate .
docker run --rm pharmaos-gate bash apps/api/scripts/gate-api.sh
```

## What it costs

Measured from the parts on 2026-12-16 (the image itself was not built in the sandbox
this was written in - there is no container runtime there, so the first build is the
first real verification of the file):

- `python:3.12-slim-bookworm` ~130 MB;
- `postgresql-17` + `postgresql-client-17` + `libicu72` ~150 MB installed;
- the pinned Python dependencies (`[dev,cloud]`) ~240 MB of site-packages;
- **about 600-650 MB on disk, 3-5 minutes to build cold, under a minute warm.**

## It proves itself

The last layer of the Dockerfile runs `tests/test_gate_environment.py` inside the image.
That test does not look for a flag or a file name: it runs `initdb` with the product's
locale contract, asks `pg_dump` and `pg_restore` their versions and compares their major
to the server's, imports celery and redis and checks the daily task is registered. A
build that cannot do those things fails at build time, which is the difference between an
image that claims the capability and one that has it.

## The one change the gate needs

`gate-api.sh` belongs to the release agent. It needs one line, immediately after
`cd "$REPO/apps/api" || exit 1` (line 153 today):

```bash
"$PY" -m pytest tests/test_gate_environment.py -q --tb=line \
  || { echo "FAIL  api gate: this image cannot run what the gate tests (see above)"; exit 1; }
```

That is belt and braces with the build-time check - it catches an image that was built
somewhere else, or a runner whose PATH points at a different PostgreSQL than the image's.

## How it gets used, today

This is the part that decides whether the image is worth anything, so it is written down
plainly:

- **No workflow runs the API gate.** `apps/api/scripts/gate-api.sh` is reachable only from
  `apps/web/package.json` (`pnpm gate:api`), which is a person running it by hand. The
  Linux gate has never been in CI.
- **The one CI suite runs on a self-hosted Windows runner and uses no containers.** Nothing
  under `.github/workflows/` or `tools/` invokes docker, and `suite-windows.yml` runs
  `tools/test-local.ps1`, which finds PostgreSQL through `-PgBin` or
  `%USERPROFILE%\scoop\apps\postgresql\current\bin`. That path already refuses to
  continue when ICU is missing: it calls initdb with `--locale-provider=icu
--icu-locale=ar-EG` and dies naming the build if it fails (`tools/test-local.ps1:184`).
  So on Windows the requirement is already loud; it is the Linux gate that had no
  environment at all.
- **So the image is wired by a job that has a container runtime**, not by editing the
  Windows job. `.github/workflows/gate-image.yml` does exactly that: it builds
  `Dockerfile.gate`, re-runs the capability check on the built image, then runs the gate
  inside it. It needs a runner with a container runtime, which this account does not have
  today, and its header says so - it will queue rather than run. A workflow that queues and
  explains itself is honest; a missing one is silence.
- **The fact that matters without a container is checkable now.**
  `apps/api/tests/test_gate_last_green.py` compares the gate's own last-green record
  (`apps/api/scripts/gate-api-last-green.txt`) with HEAD and fails when they differ, naming
  the sha and when that run happened. It needs no Docker, no database and no cluster, so it
  runs in the suite that does execute - which turns "we think the gate ran" into a fact that
  is either true or red. Its red means "nobody has proved this commit", not "this commit is
  broken"; those two used to be indistinguishable.

  **The rule that makes it a step instead of an obstacle: a commit is not mergeable to
  `main` until its own sha is in that record.** The record is written only by a full green
  run - the write sits behind the PARTIAL guard in `gate-api.sh:419-422`, and
  `test_only_a_full_green_run_can_write_the_record` fails if a second writer appears or the
  guard moves. Enforcing the rule belongs where merges happen (the release queue), not in
  this document.

If the self-hosted runner turns out to have Docker Desktop, the same job can run there and
the hosted-runner question disappears. That is a fact about the machine, not about this
file, and it needs one `docker version` on the runner to settle.

## For a dev box without root

`apps/api/scripts/provision-gate-postgres.sh extract /tmp/pgb17` unpacks the Ubuntu
packages without root and prints the environment to export. It is honest about its limit:
a Debian PostgreSQL is not relocatable, so `initdb` looks for its data files at
`/usr/share/postgresql/17`, which a non-root user cannot create. On such a machine the
capability test will fail at the `initdb` step and name that reason. The image is the
supported path; the script is a convenience for a laptop.

## The caveat this file is here to remove

The verification that produced the before/after numbers ran on a **composite**: ICU-capable
17.0 server binaries with 17.12 client tools from the package, because no single coherent
build could be assembled without root. That is a limit of the measurement, not a method -
the image installs one coherent build from apt. When the image has been built once, re-run
`tests/test_gate_environment.py` and the affected suites inside it and delete this section
rather than letting the caveat age into folklore.

And treat the first build as the expected outcome of an unbuilt Dockerfile rather than as a
regression: nothing has ever executed this file, so a missing package, a moved repository
URL or a `COPY` that picks up the wrong directory is the normal first result. Fix it, then
delete this paragraph with the one above.

## When there is no container runtime and no root: the working substitute (2026-12-20)

The `extract` path above is not just limited on such a machine, it is unusable, and the
reason is worth writing down because the failure looks like a corrupt download:

- the Debian `postgresql-17` binaries have `/usr/share/postgresql/17` **compiled in**, so
  `initdb` refuses with `file "/usr/share/postgresql/17/postgres.bki" does not exist` and,
  once past that with `-L`, the backend refuses with
  `could not open directory "/usr/share/postgresql/17/timezonesets"`. Repointing the
  `share` symlink does not help: the path is absolute in the binary, and a non-root user
  cannot create it.

What does work, and was used to run `test_hardening_m8.py`, `test_query_plans.py` and 200
more tests on 2026-12-20:

1. **Server**: the relocatable PostgreSQL 17 build that ships for the zonky embedded-postgres
   project. It is ICU-capable and relocates cleanly, so `initdb --locale-provider=icu
   --icu-locale=ar-EG` succeeds from any directory.

   ```
   curl -sL -o /tmp/zk.jar https://repo1.maven.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/17.12.0/embedded-postgres-binaries-linux-amd64-17.12.0.jar
   mkdir -p /tmp/zk && cd /tmp/zk && python3 -c "import zipfile;zipfile.ZipFile('/tmp/zk.jar').extractall('/tmp/zk')"
   tar -xJf /tmp/zk/postgres-linux-x86_64.txz -C /tmp/zk
   LD_LIBRARY_PATH=/tmp/zk/bin/../lib /tmp/zk/bin/initdb -D /tmp/pgdata_icu -U postgres -A trust -E UTF8 \
     --locale-provider=icu --icu-locale=ar-EG
   ```

2. **Client tools**: the jar contains `initdb`, `pg_ctl` and `postgres` and nothing else, so
   `psql`, `createdb`, `pg_dump` and `pg_restore` still have to come from somewhere. The
   `extract` path above supplies exactly those and they run fine against this server
   (`pg_dump` of the same major, which is what the backup tests require).

3. **Database**: create it with the product's own locale contract, or `test_gate_environment`
   and the Arabic search checks will not mean anything:
   `createdb ... -T template0 -E UTF8 --locale-provider=icu --icu-locale=ar-EG --locale=C.UTF-8`.

Then `PYTHONPATH=apps/api/src`, `PG_BIN_DIR=<client bin>`, and the usual
`TEST_DATABASE_URL=postgresql://postgres:pass@127.0.0.1:55444/<name>_qa_<name>`. The QA guard
accepts it as long as the port and the `_qa_` marker match.

If `provision-gate-postgres.sh` grows a `zonky` mode, it should do 1 and 2 together and say
that the client tools come from the packages while the server comes from the jar - a mixed
provenance that is fine for a laptop and wrong for the image, which is why the image stays
the supported path.
