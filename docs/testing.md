> RUNNING PYTEST IN A SANDBOX: set PYTHONPATH=<tree>/apps/api/src. Without it the sandbox
> python resolves pharmaos_api to /tmp/verify/apps/api/src, a different checkout, and the
> suite reports a pass or a failure about code that is not in the tree you are working on.

# Running the api suite

## A pytest line against a shared database is not evidence

`pharmaos_qa_fresh2` and the other long-lived QA databases are not instruments. On 20 December the
shared QA database was 164 migrations behind `main`; a full `pytest apps/api/tests` run against it
returned 1001 setup errors, every one of them from `_no_leaked_transaction` failing at setup before a
test body ran. Nothing in that run described the tree. A lane that quotes a count from it is quoting
the database.

## The instrument that is one: a database per run, from the tree

`apps/api/scripts/gate-api.sh` provisions its own database, applies the tree's migrations to it, runs
the suite in chunks and throws the database away. That is the only count worth quoting, and it names
the sha it ran on.

Run it with the interpreter and the PostgreSQL binaries you have, and let it finish:

```sh
PYTHON=python PGBIN=/usr/lib/postgresql/17/bin bash apps/api/scripts/gate-api.sh
```

If a shared database must be used anyway, apply the tree's migrations to it first and say so beside
the number - a count from a database nobody migrated is a count of the database's age.
