---
name: pharmaos-postgres-migrations
description: >-
  Use when a change touches the schema, a seed, a model, or a query heavy enough to need an index.
  Never edits an applied migration, always adds a new one with a paired down file, and proves the pair
  by running up, down in reverse, clean and re-up, from an empty database and from an upgraded one.
---

# Postgres migrations

A migration's number is its identity. A database at version N has to mean one thing, forever.

> **THE RULE THIS FILE IS UNDER, the same one in all six `pharmaos-*` skills.** A fix that would change
> commercial behaviour - pricing, tax, stock, permissions, licensing - stops immediately and comes back
> as a decision the owner has to make. The agent fixes quality and security. It does not invent business
> rules, and a new constraint on money, stock or permissions is one.

## Use when

- Any change under `supabase/migrations/`, `packages/db/downs/`, or to a model in
  `apps/api/src/pharmaos_api/models/`.
- Any seed change, and any query whose plan needs an index on a hot column.

## The shape of the tree

- **Up files:** `supabase/migrations/<14-digit version>_<name>.sql`, 262 of them on 1 Jan 2027. The runner
  is `apps/api/src/pharmaos_api/migrations_runner.py`: one transaction per file, in filename order, the
  version and its content hash recorded in `_pharmaos_migrations` inside the same transaction, so a crash
  cannot leave a migration applied but untracked. The bash path
  (`packages/db/scripts/apply-migrations.sh`) has identical semantics.
- **Down files:** `packages/db/downs/<version>_down.sql`, one per up file (263 on disk at that count, so
  the pairing is not hypothetical). `packages/db/scripts/verify-up-down.sh` fails on a missing pair before
  it applies anything.
- **Seeds** are code-defined and re-apply on every run, "code wins": `packages/db/scripts/generate-rbac-seed.ts`
  generates the RBAC seed from `packages/shared/permissions.ts`, and `tools/check-migrations.ps1` gate 1
  fails on drift.

## Hard rules

1. **Never edit an applied migration.** `check:migration-immutability` enforces it. A correction is a new
   file, in a new commit.
2. **A new number, unique across the tree.** `apps/api/scripts/check-migration-ids.py` fails when two
   migrations carry one number; its ratchet pins the historical collisions and may only fall. A down file
   shares its up file's number by design and is not a second migration.
3. **A paired down file, tested.** New up without `packages/db/downs/<version>_down.sql` fails the pairing
   check. The down is written in the same commit as the up.
4. **Up, down, clean, re-up.** `DATABASE_URL=... packages/db/scripts/verify-up-down.sh`: apply every
   migration in order, apply every down in reverse order, assert no application objects remain, apply
   every up again. That last step is the one people skip, and it is the one that catches a down that left
   the schema unappliable.
5. **From empty, and from an upgraded database.** A migration tested only on a database that already had
   the tables is untested for the install that matters. `apps/api/scripts/check-upgrade-path.py` is the
   upgrade half; the gate image runs "Migrations up/down/re-up · seed freshness · double apply".
6. **Models match migrations.** `check:models-match-migrations` (and
   `apps/api/scripts/check_models_match_migrations.py`) and `check-schema-parity.py` compare the two
   descriptions of the schema. A model changed without a migration is a green tree that cannot install.
7. **Seeds idempotent and environment-safe.** The second apply only skips (`tools/check-migrations.ps1`
   gate 3). No seed carries an account with a known password; `apps/api/src/pharmaos_api/security/data/common_passwords.txt`
   is the reject list the product uses.
8. **Indexes on the hot columns.** `branch_id`, `business_day` and `status` are what the day reports, the
   POS reads and the stock queries filter on. A new query that filters on a fourth column needs a plan,
   not an opinion: `EXPLAIN` before and after.

## Limits

- No renumbering an applied migration. A number that has shipped cannot be renamed without becoming an
  unapplied migration somewhere.
- No destructive change without a down file that restores the shape, and no down that only drops what the
  up created while leaving rows, triggers or grants behind.
- No seed with a fixed password, and no fixture that grants a branch to a test actor as a shortcut
  (`apps/api/scripts/check-test-seeds-grant-a-branch.py` exists because one did).
- No hand-run SQL on a device or a gate database to "fix" a migration. If the migration was wrong, the
  correction is a new one.
- No raising a ratchet, and no editing `check-migration-ids.ratchet.json` upward.

## Checklist

- [ ] New file, new number, no applied file touched.
- [ ] Paired down file written and tested.
- [ ] Up / down / clean / re-up green, quoted.
- [ ] Upgrade path green on a database that already had the schema.
- [ ] Models, migrations and schema parity agree.
- [ ] Seeds idempotent, no known-password account.
- [ ] Index decision written down for a new hot filter.

## What this file does not own

`skills/pharmaos-money-pos-invariants/SKILL.md` owns what the money tables mean. `skills/gate-red-diagnosis/SKILL.md`
owns a red chunk in the migration job. `skills/pharmaos-audit-remediation/SKILL.md` owns the ledger this
work is recorded in.
