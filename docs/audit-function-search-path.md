# Every function a migration creates, under a pinned `search_path`

The question the 2026-12-16 restore drill left open: a restore puts the schema back
but nothing calls it, so a body that names a table or a helper without its schema
looks healthy until the pharmacy touches it. `arabic_search_fold` was one instance
and is already fixed at the source (`20261216000100_arabic_search_key.sql`). This is
the audit of the other 58.

## What was measured

59 functions, from 68 `CREATE [OR REPLACE] FUNCTION` statements across the
migrations (eight names are redefined; the live definition is the one audited).
Extension-owned functions are excluded: `CREATE EXTENSION` creates them, not a
migration, and the dump restores the extension itself.

Every function was **called**, on a cluster migrated from this tree by the product's
own runner (`apps/api/scripts/gate-api-migrate.py`), under two pinned paths:

| path              | who pins it                                                                                      |
| ----------------- | ------------------------------------------------------------------------------------------------ |
| `''`              | the dump preamble (`set_config('search_path', '', false)`) and an index build                    |
| `public, pg_temp` | what this product pins on its own trigger helpers (`20261210001700_pin_trigger_search_path.sql`) |

A trigger function cannot be called directly, so it was fired through a temporary
clone of the table its trigger is attached to (`CREATE TEMP TABLE ... AS SELECT ...
WITH NO DATA`, so no constraint is copied and a row can exist with NULLs), with the
real trigger's timing and events reproduced. The clone is deliberate: it proves the
body resolves its own names, which is the property under audit, without needing a
fully valid business row first.

Every exercise ran in **its own connection**, inside a transaction that was rolled
back. Its own connection on purpose: PL/pgSQL caches a plan per session, so a body
compiled once under a wider path keeps passing in that session and the audit reports
a clean bill of health for a function that fails on its first real call. 658
exercises in total: 464 clean, 148 that ended in the product's own guard refusing
(which is a pass - the body ran and resolved), 46 unresolved.

## Reproduce it

```
python apps/api/scripts/gate-api-migrate.py <dsn> <repo-root>
python apps/api/scripts/audit-function-search-path.py <dsn>          # exit 1 if any fail
python apps/api/scripts/audit-function-search-path.py <dsn> --json /tmp/audit.json -v
```

And the restore itself, which is what the drill does:

```
pg_dump -Fc -d <source> -f /tmp/tree.dump          # pg_dump 17 against a 17 server
createdb <target>
pg_restore -d <target> /tmp/tree.dump              # succeeds either way
python apps/api/scripts/audit-function-search-path.py <target>
```

Measured that way on this tree: the dump **restores without a single error**, and
then 22 of its 59 functions raise when called with nothing on the path. That is the
failure mode worth naming: the restore looks successful and the functions are dead.

## The result

- functions audited: **59**
- functions that failed under a pinned path: **22**
- functions that failed after the qualification migration: **0**
- of the 37 that passed, 6 pass because they pin their own `search_path`
  (`medications_set_name_key`, `trg_invoices_subtotal`, `trg_invoice_items_subtotal`,
  `trg_returns_subtotal`, `trg_return_items_subtotal`, `trg_normalize_shelf`); the
  other 31 already qualify what they touch.

| #   | function                                          | created in (live definition)                                  | pinned `search_path`          | exercises | before            | resolves after |
| --- | ------------------------------------------------- | ------------------------------------------------------------- | ----------------------------- | --------- | ----------------- | -------------- |
| 1   | `public.arabic_search_fold`                       | `20261210001200_arabic_search_variants.sql:37`                | `-`                           | 4         | resolves          | yes            |
| 2   | `public.arabic_search_squash`                     | `20261210001200_arabic_search_variants.sql:94`                | `-`                           | 4         | resolves          | yes            |
| 3   | `ref.assert_publishable`                          | `20261212210000_ref_catalog_ingest.sql:143`                   | `-`                           | 4         | resolves          | yes            |
| 4   | `public.audit_chain_anchor`                       | `20261212000900_audit_chain_anchors.sql:53`                   | `-`                           | 4         | **fails** (42P01) | yes            |
| 5   | `public.audit_chain_anchor_check`                 | `20261212000900_audit_chain_anchors.sql:81`                   | `-`                           | 4         | **fails** (42P01) | yes            |
| 6   | `public.audit_chain_anchor_gap`                   | `20261212001400_audit_anchor_cadence.sql:64`                  | `-`                           | 4         | **fails** (42P01) | yes            |
| 7   | `public.audit_chain_anchor_if_due`                | `20261212002000_anchor_verify_backoff.sql:39`                 | `-`                           | 4         | **fails** (42P01) | yes            |
| 8   | `public.audit_chain_append`                       | `20261212000500_audit_chain_dense_positions.sql:21`           | `-`                           | 4         | **fails** (42P01) | yes            |
| 9   | `public.audit_chain_verify`                       | `20261212000600_audit_chain_verify_findings.sql:15`           | `-`                           | 4         | **fails** (42P01) | yes            |
| 10  | `public.audit_row_hash`                           | `20261212000200_audit_hash_chain.sql:34`                      | `-`                           | 4         | **fails** (42883) | yes            |
| 11  | `public.catalog_batch_row_guard`                  | `20261210000600_catalog_identity_packaging_pipeline.sql:280`  | `-`                           | 4         | resolves          | yes            |
| 12  | `public.catalog_batch_transition_guard`           | `20261210000600_catalog_identity_packaging_pipeline.sql:207`  | `-`                           | 4         | resolves          | yes            |
| 13  | `public.catalog_demo_stock_purge`                 | `20261210000700_catalog_workbook_import.sql:104`              | `-`                           | 4         | **fails** (42P01) | yes            |
| 14  | `public.catalog_demo_stock_purge_all`             | `20261210000700_catalog_workbook_import.sql:119`              | `-`                           | 4         | **fails** (42P01) | yes            |
| 15  | `public.catalog_fact_guard`                       | `20261210000600_catalog_identity_packaging_pipeline.sql:391`  | `-`                           | 4         | resolves          | yes            |
| 16  | `public.catalog_field_provenance_open`            | `20261210000600_catalog_identity_packaging_pipeline.sql:928`  | `-`                           | 4         | **fails** (42P01) | yes            |
| 17  | `public.catalog_forbid_mutation`                  | `20261210000600_catalog_identity_packaging_pipeline.sql:58`   | `-`                           | 6         | resolves          | yes            |
| 18  | `public.catalog_gtin_valid`                       | `20261210000600_catalog_identity_packaging_pipeline.sql:71`   | `-`                           | 4         | resolves          | yes            |
| 19  | `public.catalog_identity_bump_version`            | `20261210000600_catalog_identity_packaging_pipeline.sql:495`  | `-`                           | 4         | resolves          | yes            |
| 20  | `public.catalog_identity_mirror_guard`            | `20261210000600_catalog_identity_packaging_pipeline.sql:751`  | `-`                           | 4         | **fails** (42P01) | yes            |
| 21  | `public.catalog_price_mirror_guard`               | `20261210000600_catalog_identity_packaging_pipeline.sql:803`  | `-`                           | 4         | **fails** (42P01) | yes            |
| 22  | `public.catalog_price_mirror_sync`                | `20261210000600_catalog_identity_packaging_pipeline.sql:725`  | `-`                           | 4         | **fails** (42P01) | yes            |
| 23  | `public.catalog_price_version_immutable`          | `20261210000600_catalog_identity_packaging_pipeline.sql:652`  | `-`                           | 6         | resolves          | yes            |
| 24  | `public.catalog_price_version_open`               | `20261210000600_catalog_identity_packaging_pipeline.sql:679`  | `-`                           | 4         | **fails** (42P01) | yes            |
| 25  | `public.check_invoice_subtotal`                   | `20261208000300_ledger_subtotal_invariant.sql:17`             | `-`                           | 4         | **fails** (42P01) | yes            |
| 26  | `public.check_return_subtotal`                    | `20261208000300_ledger_subtotal_invariant.sql:35`             | `-`                           | 4         | **fails** (42P01) | yes            |
| 27  | `public.ddi_ack_token_consume_guard`              | `20261128000100_ddi_operational.sql:82`                       | `-`                           | 4         | resolves          | yes            |
| 28  | `public.ddi_audit_no_modify`                      | `20261128000300_ddi_audit_log.sql:35`                         | `-`                           | 6         | resolves          | yes            |
| 29  | `public.forbid_audit_mutation`                    | `20260711000600_audit_log.sql:45`                             | `-`                           | 12        | resolves          | yes            |
| 30  | `public.forbid_audit_truncate`                    | `20261211002000_audit_truncate_guard.sql:10`                  | `-`                           | 4         | resolves          | yes            |
| 31  | `public.forbid_closed_session_till_change`        | `20261212001500_cash_session_till_guard.sql:25`               | `-`                           | 4         | resolves          | yes            |
| 32  | `public.forbid_completed_invoice_amount_change`   | `20261212000400_invoice_amount_immutability_hardening.sql:23` | `-`                           | 4         | resolves          | yes            |
| 33  | `public.forbid_completed_invoice_line_change`     | `20261212000400_invoice_amount_immutability_hardening.sql:51` | `-`                           | 6         | **fails** (42P01) | yes            |
| 34  | `public.forbid_controlled_substance_mutation`     | `20260711001800_prescriptions_controlled.sql:96`              | `-`                           | 6         | resolves          | yes            |
| 35  | `public.forbid_financial_delete`                  | `20261212001200_financial_delete_guards.sql:23`               | `-`                           | 12        | resolves          | yes            |
| 36  | `public.forbid_financial_truncate`                | `20261212001300_financial_truncate_guard.sql:14`              | `-`                           | 12        | resolves          | yes            |
| 37  | `public.forbid_financial_update`                  | `20261212001700_financial_update_guard.sql:37`                | `-`                           | 24        | resolves          | yes            |
| 38  | `public.forbid_ledger_mutation`                   | `20261212001800_ledger_guard_names_the_table.sql:18`          | `-`                           | 24        | resolves          | yes            |
| 39  | `public.forbid_license_clock_mutation`            | `20260711002900_license_state.sql:96`                         | `-`                           | 6         | resolves          | yes            |
| 40  | `public.forbid_license_clock_truncate`            | `20260711002900_license_state.sql:109`                        | `-`                           | 2         | resolves          | yes            |
| 41  | `public.ledger_subtotal_mismatches`               | `20261208000300_ledger_subtotal_invariant.sql:101`            | `-`                           | 4         | **fails** (42P01) | yes            |
| 42  | `public.medication_name_key_sql`                  | `20261210000400_medication_name_key_unicode.sql:30`           | `-`                           | 4         | resolves          | yes            |
| 43  | `public.medications_set_name_key`                 | `20261210000400_medication_name_key_unicode.sql:111`          | `search_path=public, pg_temp` | 8         | resolves          | yes            |
| 44  | `public.normalize_arabic`                         | `20260711000300_catalog_schema.sql:26`                        | `-`                           | 4         | resolves          | yes            |
| 45  | `public.normalize_shelf_code`                     | `20260711003100_shelf_location_norm.sql:19`                   | `-`                           | 4         | resolves          | yes            |
| 46  | `public.pharmaos_search_key`                      | `20261216000100_arabic_search_key.sql:75`                     | `-`                           | 4         | resolves          | yes            |
| 47  | `public.receipt_price_check_guard`                | `20261213000100_receipt_price_checks.sql:117`                 | `-`                           | 4         | resolves          | yes            |
| 48  | `public.ref_attestation_validate`                 | `20261213000200_ddi_attestation_binding.sql:81`               | `-`                           | 8         | **fails** (42P01) | yes            |
| 49  | `public.ref_dataset_require_covering_attestation` | `20261213000200_ddi_attestation_binding.sql:158`              | `-`                           | 8         | resolves          | yes            |
| 50  | `public.ref_row_requires_covering_attestation`    | `20261213000200_ddi_attestation_binding.sql:207`              | `-`                           | 48        | resolves          | yes            |
| 51  | `public.return_branch_guard`                      | `20261210001100_return_scope_guards.sql:23`                   | `-`                           | 8         | **fails** (42P01) | yes            |
| 52  | `public.return_item_scope_guard`                  | `20261210001100_return_scope_guards.sql:49`                   | `-`                           | 8         | **fails** (42P01) | yes            |
| 53  | `public.touch_row`                                | `20260711000200_core_schema.sql:20`                           | `-`                           | 264       | resolves          | yes            |
| 54  | `public.trg_invoice_items_subtotal`               | `20261208000300_ledger_subtotal_invariant.sql:60`             | `search_path=public, pg_temp` | 10        | resolves          | yes            |
| 55  | `public.trg_invoices_subtotal`                    | `20261208000300_ledger_subtotal_invariant.sql:53`             | `search_path=public, pg_temp` | 8         | resolves          | yes            |
| 56  | `public.trg_normalize_shelf`                      | `20260711003100_shelf_location_norm.sql:81`                   | `search_path=public, pg_temp` | 8         | resolves          | yes            |
| 57  | `public.trg_return_items_subtotal`                | `20261208000300_ledger_subtotal_invariant.sql:74`             | `search_path=public, pg_temp` | 10        | resolves          | yes            |
| 58  | `public.trg_returns_subtotal`                     | `20261208000300_ledger_subtotal_invariant.sql:67`             | `search_path=public, pg_temp` | 8         | resolves          | yes            |
| 59  | `public.validate_license_clock_chain`             | `20260711002900_license_state.sql:126`                        | `-`                           | 4         | **fails** (42P01) | yes            |

## The failures, with the message each raised

**`public.audit_chain_anchor`**

- `42P01` relation "audit_logs" does not exist  
  via null arguments: SELECT \* FROM "public"."audit_chain_anchor"(NULL::uuid, NULL::uuid, NULL::character varying, NULL::uuid) under `search_path=''`

**`public.audit_chain_anchor_check`**

- `42P01` relation "audit_logs" does not exist  
  via null arguments: SELECT \* FROM "public"."audit_chain_anchor_check"() under `search_path=''`

**`public.audit_chain_anchor_gap`**

- `42P01` relation "audit_logs" does not exist  
  via null arguments: SELECT \* FROM "public"."audit_chain_anchor_gap"() under `search_path=''`

**`public.audit_chain_anchor_if_due`**

- `42P01` relation "audit_logs" does not exist  
  via null arguments: SELECT \* FROM "public"."audit_chain_anchor_if_due"(NULL::character varying, NULL::integer, NULL::bigint, NULL::integer) under `search_path=''`

**`public.audit_chain_append`**

- `42P01` relation "audit_logs" does not exist  
  via trg_audit_chain_append on public.audit_logs (BEFORE INSERT FOR EACH ROW) :: insert default under `search_path=''`

**`public.audit_chain_verify`**

- `42P01` relation "audit_logs" does not exist  
  via null arguments: SELECT \* FROM "public"."audit_chain_verify"() under `search_path=''`

**`public.audit_row_hash`**

- `42883` function digest(text, unknown) does not exist  
  via null arguments: SELECT "public"."audit_row_hash"(NULL::bigint, NULL::uuid, NULL::character varying, NULL::uuid, NULL::character varying, NULL::uuid, NULL::character varying, NULL::uuid, NULL::inet, NULL::jsonb, NULL::timestamp with time zone, NULL::text) under `search_path=''`

**`public.catalog_demo_stock_purge`**

- `42P01` relation "catalog_demo_stock" does not exist  
  via null arguments: SELECT "public"."catalog_demo_stock_purge"(NULL::uuid) under `search_path=''`

**`public.catalog_demo_stock_purge_all`**

- `42P01` relation "catalog_demo_stock" does not exist  
  via null arguments: SELECT "public"."catalog_demo_stock_purge_all"() under `search_path=''`

**`public.catalog_field_provenance_open`**

- `42P01` relation "catalog_field_provenance" does not exist  
  via trg_field_provenance_open on public.catalog_field_provenance (BEFORE INSERT FOR EACH ROW) :: insert default under `search_path=''`

**`public.catalog_identity_mirror_guard`**

- `42P01` relation "catalog_product_identities" does not exist  
  via trg_medications_identity_mirror on public.medications (BEFORE UPDATE FOR EACH ROW) :: update changed values under `search_path=''`

**`public.catalog_price_mirror_guard`**

- `42P01` relation "catalog_price_versions" does not exist  
  via trg_medication_packaging_price_mirror on public.medication_packaging (BEFORE UPDATE FOR EACH ROW) :: update changed values under `search_path=''`

**`public.catalog_price_mirror_sync`**

- `42P01` relation "medication_packaging" does not exist  
  via trg_price_version_mirror on public.catalog_price_versions (AFTER INSERT FOR EACH ROW) :: insert default under `search_path=''`

**`public.catalog_price_version_open`**

- `42P01` relation "catalog_price_versions" does not exist  
  via trg_price_version_open on public.catalog_price_versions (BEFORE INSERT FOR EACH ROW) :: insert default under `search_path=''`

**`public.check_invoice_subtotal`**

- `42P01` relation "invoices" does not exist  
  via null arguments: SELECT "public"."check_invoice_subtotal"(NULL::uuid) under `search_path=''`

**`public.check_return_subtotal`**

- `42P01` relation "returns" does not exist  
  via null arguments: SELECT "public"."check_return_subtotal"(NULL::uuid) under `search_path=''`

**`public.forbid_completed_invoice_line_change`**

- `42P01` relation "invoices" does not exist  
  via trg_invoice_items_immutable on public.invoice_items (BEFORE DELETE OR UPDATE FOR EACH ROW) :: update same values under `search_path=''`

**`public.ledger_subtotal_mismatches`**

- `42P01` relation "invoices" does not exist  
  via null arguments: SELECT \* FROM "public"."ledger_subtotal_mismatches"() under `search_path=''`

**`public.ref_attestation_validate`**

- `42P01` relation "users" does not exist  
  via trg_ref_attestation_validate on ref.attestation (BEFORE INSERT OR UPDATE FOR EACH ROW) :: insert populated under `search_path=''`

**`public.return_branch_guard`**

- `42P01` relation "invoices" does not exist  
  via trg_returns_branch_guard on public.returns (BEFORE INSERT OR UPDATE FOR EACH ROW) :: insert default under `search_path=''`

**`public.return_item_scope_guard`**

- `42P01` relation "returns" does not exist  
  via trg_return_items_scope_guard on public.return_items (BEFORE INSERT OR UPDATE FOR EACH ROW) :: insert default under `search_path=''`

**`public.validate_license_clock_chain`**

- `42P01` relation "license_clock_events" does not exist  
  via trg_license_clock_chain on public.license_clock_events (BEFORE INSERT FOR EACH ROW) :: insert populated under `search_path=''`

## The unpinned path, which is the same fault from the other side

The audit asked what happens when a caller pins the path. The mirror question is
what the product pins, and the answer is nothing:

- **`SECURITY DEFINER`: 0 of the 59.** Nothing here runs with the owner's rights, so
  an unqualified name cannot be turned into privilege escalation by a caller who
  shadows a table in a schema earlier on their own path. The concern closes there.
- **No pin at any layer.** `pg_db_role_setting` is empty on a cluster migrated from
  this tree (nothing is set with `ALTER ROLE ... SET` or `ALTER DATABASE ... SET`);
  no migration sets a path at role or database level; the application's engine sets
  only `timezone` in `connect_args` (`apps/api/src/pharmaos_api/db.py`), the
  diagnostics probe sets `statement_timeout`/`lock_timeout`/read-only
  (`services/support_diagnostics.py`), and nothing in the tree builds a DSN with
  `options=-csearch_path`. A session therefore gets the PostgreSQL default,
  `"$user", public`.
- **What that means.** Every one of these functions resolves its names from the
  caller's session path. Today that is `public` and everything works; under a pinned
  path it is not, and 22 of them break. That is why the fix is qualification rather
  than a pin: a body that names its schema does not care what the caller did. The
  six trigger helpers that pin `search_path = public, pg_temp` are the other
  accepted answer, and they were left alone.

## Applying it to a database that already has data

Replacing a body cannot lose rows, but this migration replaces 22 bodies at once, so
the claim is asserted rather than reasoned. A database was migrated from this tree
(no qualification migration), then loaded with the real data from the QA database -
179 audit rows, 16 invoices with their lines, 30 medications, 46 packagings, 18 price
versions, 53 users, 2,968 rows across 109 tables - and the migration applied on top:

```
python apps/api/scripts/db-content-snapshot.py <dsn> /tmp/before.json
psql -1 -f NEXT_function_search_path_qualification.sql.pending
python apps/api/scripts/db-content-snapshot.py <dsn> /tmp/after.json
python apps/api/scripts/db-content-snapshot.py --compare /tmp/before.json /tmp/after.json
```

| check                                       | before   | after    |
| ------------------------------------------- | -------- | -------- |
| tables compared                             | 109      | 109      |
| tables whose rows or content hash differ    | -        | **0**    |
| rows                                        | 2,968    | 2,968    |
| `audit_chain_verify()` findings             | 0        | 0        |
| `audit_logs` head `chain_seq`               | 179      | 179      |
| `ledger_subtotal_mismatches()`              | 0        | 0        |
| invoices passing `check_invoice_subtotal()` | 16 of 16 | 16 of 16 |
| functions failing under a pinned path       | 22       | **0**    |

## The fix

One migration, `NEXT_function_search_path_qualification` (the release agent owns the
number). It re-creates the 22 functions with their references schema-qualified, the
way `20261216000100_arabic_search_key.sql` already records for
`pharmaos_search_key`. Nothing else moves: no signature, return type, volatility,
security or grant, so `CREATE OR REPLACE` keeps every ACL and dependent object.

The six trigger helpers that pin `search_path = public, pg_temp` instead were left
alone: they resolve, they are the documented way to harden a trigger, and rewriting
them would be churn.

One qualification deserves its own note. `audit_row_hash` calls `digest()`, which
belongs to pgcrypto, and the migration now says `public.digest`. That is true
wherever pgcrypto is installed in `public` - which is where
`20260711000100_extensions.sql` puts it (`CREATE EXTENSION` with no `SCHEMA`
clause), and where the product's own dump puts it back, because a dump records the
extension's schema. The migration therefore asserts that placement before it
creates the function and raises a named error if a cluster disagrees, and
`test_pgcrypto_is_in_the_schema_audit_row_hash_names` fails on a cluster where it
has moved. Without that guard the assumption would be a silent one, which is the
same class of defect as the one being fixed.

## The tests

`apps/api/tests/test_function_search_path_resolution.py`: one test per fixed
function, plus a ledger round trip (two audit rows and every reader over them, which
is the shape a restore actually hits), plus the pgcrypto placement guard, plus the
six pinned helpers. Each test runs with `SET LOCAL search_path = ''` and fails on
42P01/42883/42704/3F000/42702. Where a body refuses on purpose, the test names the
refusal it expects, so a guard cannot stand in for a missing table.

Measured against a cluster migrated from this tree without the migration, and the
same cluster after it:

```
pytest tests/test_function_search_path_resolution.py    # before: 23 failed, 7 passed
pytest tests/test_function_search_path_resolution.py    # after:  30 passed
```

## What could not be exercised, and why

Nothing was left uncalled: all 59 functions were called or fired, 0 unexercised.

Three limits are worth stating rather than hiding. They are different kinds of
evidence and are kept separate on purpose: a call and a scan do not prove the same
thing.

1. **A probe that does not change the thing a guard watches never reaches past the
   guard.** This is the limit that bit this audit. The first pass reported 20
   failures; `catalog_identity_mirror_guard` and `catalog_price_mirror_guard` passed
   it because both bodies start with `IF NEW.x IS NOT DISTINCT FROM OLD.x THEN
RETURN NEW` and the probe updated a row with the values it already had. They only
   fell out once the probe set the watched column to a different value. Any function
   whose early return depends on a column this audit does not vary - a status, a
   flag, a timestamp it never moves - could still be hiding a failure the same way.
2. **Eleven functions were only proven as far as their own guard.** `catalog_forbid_mutation`,
   `catalog_price_version_immutable`, `ddi_audit_no_modify`, `forbid_audit_mutation`,
   `forbid_audit_truncate`, `forbid_controlled_substance_mutation`,
   `forbid_financial_delete`, `forbid_financial_truncate`, `forbid_ledger_mutation`,
   `forbid_license_clock_mutation`, `forbid_license_clock_truncate`. Every exercise
   ended in the refusal the function exists to raise. That refusal _is_ the body, so
   the body resolved and ran; but the audit proves nothing beyond it.
3. **The static cross-check is a different instrument, not a second call.** Every
   identifier in all 59 bodies was matched against the relations, functions and types
   that exist in `public`/`ref`, with comments and string literals stripped. That
   found 28 functions holding an unqualified reference; all 28 are accounted for -
   22 qualified by this migration, 6 that pin their own path. It says a name is
   unqualified; it does not say the statement runs, and it cannot see a name that is
   built at run time. It is a net under the calls, not a replacement for them.

Not tested at all, for the record: the bodies of the extension-owned functions
(`digest`, `similarity`, `levenshtein`, ...). They are not created by a migration
and are restored by `CREATE EXTENSION`.

## Evidence

| claim                                             | command                                                                                                                                             |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| 126 migrations apply to a fresh PG 17 cluster     | `python apps/api/scripts/gate-api-migrate.py <dsn> <repo>` -> `applied 126, skipped 0, on disk 126`                                                 |
| 22 of 59 fail before, 0 after                     | `python apps/api/scripts/audit-function-search-path.py <dsn>` (exit 1 before, exit 0 after)                                                         |
| the same 22 through the restore path              | `pg_dump -Fc` / `pg_restore` into a clean database, then the audit                                                                                  |
| the up migration applies and the down reverses it | `psql -1 -f NEXT_...sql.pending` then `psql -1 -f NEXT_..._down.sql.pending`, audit again: the 22 come back                                         |
| tests fail before and pass after                  | `pytest tests/test_function_search_path_resolution.py` (23 failed/7 passed -> 30 passed)                                                            |
| no data moves on a populated database             | per-table count + row hash on 109 tables, 2,968 rows, before and after: 0 differ                                                                    |
| nothing pins a path at any layer                  | `SELECT count(*) FROM pg_db_role_setting` -> 0; `prosecdef` count -> 0; no `server_settings`/DSN `options` carrying `search_path` in `apps/api/src` |
