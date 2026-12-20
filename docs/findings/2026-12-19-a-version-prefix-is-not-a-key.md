# A version prefix is not a key

**Date:** 2026-12-19
**Files:** `apps/api/src/pharmaos_api/migrations_runner.py`, `supabase/migrations/`, `tools/design-rules/check-migration-versions.mjs`

## What was claimed, and what is true

The claim, made to the certifier and nearly written into a commit message: a version-keyed tool applies one of a
duplicated pair, so a pharmacy would install with no oversell table and no return-condition column.

That is not what would have happened on this product. The shipped runner keys on the **filename stem**:

- `migrations_runner.py:33` creates `_pharmaos_migrations (version TEXT PRIMARY KEY)`.
- `migrations_runner.py:153` (`_load_migrations`) returns `file.stem` - the whole filename without `.sql`.

So `20261217000100_license_device_binding` and `20261217000100_medication_name_key_collapses_whitespace` are two
distinct keys, and both sit as rows in the same 151-row ledger on every database built here. The runner tolerated
the duplicate prefixes all along. There is no `supabase_migrations.schema_migrations` anywhere in the tree, so no
prefix-keyed tool ships with this product either.

## What the gate is for

`check:migration-versions` is forward-looking: a convention guard for tools that are not in this tree, and for the
next person who assumes a version prefix is unique. A prefix is a sort key; a key is the stem. They are the same
thing only until someone writes a tool that believes otherwise.

The gate refuses a duplicate version and a filename without a 14-digit version, because a file a version-keyed
tool cannot see is the same failure as a duplicate. `--plant` proves it can fail.

## The risk the renames actually carry

The other direction, and this one is real: a ledger holding the **old stems** reads the five renamed files as five
pending migrations and replays them.

- Four are idempotent (`ADD COLUMN IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `DROP CONSTRAINT IF EXISTS`,
  `CREATE OR REPLACE`).
- One is not. `20261218000150_return_item_condition.sql` runs plain `ADD COLUMN condition`,
  `ADD COLUMN stock_disposition` on `return_items` and `ADD COLUMN damaged_quantity` on `medication_batches`. A
  replay fails with `column "condition" already exists`, the transaction rolls back, and `run_migrations` raises
  `MigrationError`. Loud, atomic, nothing half-applied - but an upgrade that aborts.

## Why it is safe today, and the fact that expires

The supported installed base is **zero**, measured on this tree on 2026-12-19:

- `vendor_key.py` `VENDOR_KID = ""` - the keypair has not been generated.
- `VENDOR_LICENSE_PUBLIC_KEYS` carries 0 entries.
- The refusal path refuses to start: "the vendor trust set carries 0 key(s) (none) in a production process".

No vendor key means no licence can parse, which means no activation has ever succeeded, which means no install
has ever run, which means there is no ledger anywhere to replay against.

**That chain stops being true the moment the keypair is generated and a pharmacy activates.** The renames have to
land before the first install, and this merge is that moment. That is the honest reason they go in tonight and
not later - not that they repair a defect in a tool that exists.

## What has not been exercised

The upgrade path has not been exercised because there is nothing to upgrade from. A baseline invented today would
prove the renames work against a schema nobody ever ran, so the certifier refused to build one. The line on the
sheet is "the upgrade path has not been exercised because there is nothing to upgrade from", not "upgrade path
verified".
