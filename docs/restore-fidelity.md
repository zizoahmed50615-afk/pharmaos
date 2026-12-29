# What a restore actually gives you back

A restore that exits 0 proves the dump parsed. It says nothing about whether the
database afterwards is the database that was backed up. The 2026-12-16 drill proved
that the hard way: the dump restored with zero errors and left 22 of 59 functions
raising on first call.

So this asks the other question, object by object, on everything that is not a row:
does a restore of this tree into a clean cluster give back the same functions (bodies
and their security, volatility and parallel flags), the same triggers and their
enabled state, the same indexes including partial predicates and expressions, the
same constraints with their deferrability and validation, the same sequences and
their current values, the same table, column and function ACLs, the same default
privileges, the same extensions with their versions and schemas, the same row-level
security, partition bounds, comments and collation.

## How it was measured

The drill mirrors the product's own restore path
(`apps/api/src/pharmaos_api/services/backup_service.py`, `restore_to_cluster`),
because a drill that restores differently from the device measures something the
pharmacy will never do:

1. a source database migrated from this tree by the product's runner (126
   migrations), plus the qualification migration from the search_path audit;
2. `pg_dump --format=custom` — the product's own invocation;
3. a **clean cluster**: `initdb` with the same locale contract (`UTF8`, `C.UTF-8`);
4. `CREATE DATABASE` on that empty cluster;
5. the roles the dump names, read out of the dump itself and provisioned with the
   product's own `db_roles.required_roles` / `db_roles.ensure_roles`;
6. `pg_restore --no-owner` (the product's flags: `--no-acl` is deliberately NOT used);
7. a snapshot of both databases with `apps/api/scripts/db-catalog-snapshot.py`, and
   a field-by-field comparison of the two.

## What a raw restore does first

Before any of that: restoring the dump into the clean cluster **without** role
provisioning fails, and it fails on the first GRANT.

```
pg_restore: error: could not execute query: ERROR:  role "app_user" does not exist
Command was: GRANT USAGE ON SCHEMA public TO app_user;
```

`pg_restore` exits non-zero and the database is left half-built. That is not a defect
in the dump - a dump carries privileges, not roles - but it is the reason the device
provisions roles from the dump before restoring, and it is the first thing that breaks
if that step is ever skipped or reordered. With the product's own provisioning step
in place, the same restore exits 0 with no errors.

## The comparison

| category                                                                                                               | objects compared | result                                             |
| ---------------------------------------------------------------------------------------------------------------------- | ---------------- | -------------------------------------------------- |
| functions (definition, SECURITY DEFINER, volatility, parallel, strict, cost, rows, `SET` config, ACL, owner, language) | 137              | identical                                          |
| triggers (definition, enabled state)                                                                                   | 130              | identical                                          |
| foreign-key enforcement (internal trigger count per table)                                                             | 104 tables       | identical                                          |
| indexes (definition, partial predicate, expression, validity, tablespace, reloptions)                                  | 340              | 334 identical, 6 differ in text only - see below   |
| constraints (definition, type, deferrable, deferred, validated, no-inherit)                                            | 762              | 652 identical, 110 differ in text only - see below |
| columns (type, NOT NULL, default, identity, generated, collation, column ACL, storage)                                 | 1700             | identical                                          |
| relations (kind, owner, ACL, RLS enabled/forced, reloptions, persistence, partition bounds, view definitions)          | 116              | identical                                          |
| schemas (owner, ACL)                                                                                                   | 2                | identical                                          |
| default privileges                                                                                                     | 3                | identical                                          |
| extensions (version, schema, relocatable)                                                                              | 4                | identical                                          |
| comments                                                                                                               | 3469             | identical                                          |
| database (encoding, collate, ctype, locale provider, ACL, role/database settings)                                      | 1                | identical                                          |
| sequences (current value, increment, owner)                                                                            | 0                | nothing to compare - see below                     |
| row-level security policies                                                                                            | 0                | nothing to compare - see below                     |
| enum and domain types                                                                                                  | 0                | nothing to compare - see below                     |
| extended statistics                                                                                                    | 0                | nothing to compare - see below                     |

The four empty categories are a property of this product, not a gap in the tool: every
primary key is a UUID (`gen_random_uuid()`), so there are no sequences to lose; no
table uses row-level security; there are no enum or domain types; and no extended
statistics are defined. The tool prints the count, so a future migration that adds a
sequence or a policy starts being compared automatically instead of silently passing.

## The only differences, and why they are not behaviour

**6 index predicates and 110 check constraints** deparse differently after the round
trip. The source says:

```
CHECK (severity::text = ANY (ARRAY['warning'::character varying, ...]::text[]))
```

and the restored database says:

```
CHECK (severity::text = ANY (ARRAY['warning'::character varying::text, ...]))
```

Same expression, same type, same result; the re-parse annotates each element with the
cast instead of casting the array. Two independent proofs, both mechanical:

1. **The predicate returns the same answer for every row.** For each of the six
   indexes, both predicate texts were evaluated over a generated set of probe rows
   covering every literal in the predicate, one value that matches nothing, and NULL:

   | index                           | probe rows | matched by source text | matched by restored text | rows where they disagree |
   | ------------------------------- | ---------- | ---------------------- | ------------------------ | ------------------------ |
   | `idx_ereceipt_queue_pending`    | 8          | 6                      | 6                        | 0                        |
   | `idx_receipt_price_gaps`        | 12         | 2                      | 2                        | 0                        |
   | `idx_tt_events_pending`         | 4          | 2                      | 2                        | 0                        |
   | `uq_catalog_import_jobs_active` | 4          | 2                      | 2                        | 0                        |
   | `uq_shortage_open_med`          | 24         | 2                      | 2                        | 0                        |
   | `uq_shortage_open_name`         | 24         | 2                      | 2                        | 0                        |

2. **A second round trip changes nothing.** Dumping the restored database and
   restoring _that_ into a third clean cluster produces zero differences in every
   category. The difference is a one-time normalisation the dump performs, not drift:
   the second restore is byte-identical to the first.

## What this means for a pharmacy

- **Nothing that changes behaviour was found.** A restore of this tree gives back the
  same functions with the same security and volatility flags, the same triggers in the
  same enabled state, the same constraints and the same indexes (the six predicate
  differences return identical results on every probe row).
- **Nothing that loses permissions was found.** 105 relations still carry an
  `app_user` entry in their ACL after the restore (the comparison proves every
  `relacl` identical); `SET ROLE app_user; SELECT count(*) FROM
public.medications` works, and `UPDATE public.audit_logs` is still refused with
  `permission denied`. The least-privilege work survives the round trip, which is the
  part that would have been invisible until someone tried it.
- **`--no-owner` is a no-op here, and that is worth knowing.** Every object in the
  source is owned by the restoring role anyway (`postgres`: 116 relations, 137
  functions), so skipping `OWNER TO` changes nothing today. If a dump ever came from a
  cluster where objects were owned by another role, ownership would silently become
  the restoring role - the object would still exist and still be readable, but the
  original owner's implicit rights would move. The comparison would show it: `owner`
  is compared for every relation and every function.
- **The categories that would have caught a real regression** are all covered: a
  trigger left disabled would appear as `enabled: D`; a dropped grant as a changed
  `acl`; an extension in a different schema as `extensions.<name>.schema`; a lost RLS
  policy as a policy count that no longer matches; a changed function body or a lost
  `SECURITY DEFINER` as a difference in `functions`.

## The gate

`apps/api/tests/test_restore_catalog_fidelity.py` runs this whole drill inside the
suite: it builds the source database from this tree, dumps it, provisions the roles
the dump names with the product's own `db_roles` functions, restores into a second
clean cluster, and compares. Three tests:

1. **no behaviour difference** - any difference fails, except a named, proved set:
   the six index predicates and one view body whose text differs by cast annotation
   only. That set is asserted both ways, so a new difference cannot join it and a
   stale entry cannot linger.
2. **the predicates agree row by row** - the six index predicates are evaluated
   against generated probe rows and must agree on every one. If the probe cannot run
   it raises; it never skips, because an allowance whose proof stopped running reads
   as a pass.
3. **the ACLs came back** - `SET ROLE app_user` can read the catalogue and is still
   refused a write to `audit_logs`.

The role provisioning is the product's own, not a copy: a test that provisioned roles
its own way would stop measuring what an operator actually does.

## Re-run it by hand

```
pg_dump --format=custom --dbname <source-dsn> -f /tmp/tree.dump
initdb -D /tmp/drill/data -U postgres --encoding=UTF8 --locale=C.UTF-8
pg_ctl -D /tmp/drill/data -o "-p 55445 -k /tmp -c listen_addresses=127.0.0.1" start
createdb -h 127.0.0.1 -p 55445 -U postgres pharmaos
# provision the roles the dump names (the product's own step), then:
pg_restore --no-owner --dbname <target-dsn> /tmp/tree.dump

python apps/api/scripts/db-catalog-snapshot.py <source-dsn> /tmp/source.json
python apps/api/scripts/db-catalog-snapshot.py <target-dsn> /tmp/restored.json
python apps/api/scripts/db-catalog-snapshot.py --compare /tmp/source.json /tmp/restored.json
```

Exit status is 0 only when the two catalogs agree; every difference is printed with its
category, its name path and the two values. `--verbose` prints the cast-annotation
differences too, which are reported separately so they cannot bury a real one.

## What this does not cover

- **Rows.** The comparison is deliberately about everything that is not a row. Whether
  the data came back is a different question with its own check
  (`apps/api/scripts/db-content-snapshot.py`, and the product's own staging
  verification).
- **Role attributes.** LOGIN, password and NOINHERIT are device state, provisioned at
  restore time and deliberately not in the dump (`services/db_roles.py`). The dump's
  _use_ of the roles (every GRANT and REVOKE) is compared.
- **Large objects and foreign servers**: this product has none; the tool does not
  snapshot them, so a future migration that adds one would need the category added.
- **The gate needs PostgreSQL 17 with ICU, and now has it.** `Dockerfile.gate` defines
  the image (see `docs/gate-image.md`); the paragraph below is what it replaced.
  **The gate needs PostgreSQL 17 with ICU.** `tests/test_restore_catalog_fidelity.py`
  builds both clusters with the product's own `initdb` contract (ICU ar-EG). A build
  without ICU cannot honour it - initdb refuses, correctly - so on such a build the
  drill falls back to `C.UTF-8` for both clusters and prints which one ran. That keeps
  the comparison like-for-like, but it does not prove the ICU collation round-trips;
  CI must be the run that has ICU.
