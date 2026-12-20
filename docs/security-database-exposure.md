# Who can reach the database, and why there is no row level security

Decision record for the launch-readiness review item "no RLS policies across 166
migrations". Written 2026-12-20.

## What the product actually exposes

Nothing in PharmaOS lets a client talk to PostgreSQL.

- The API is a Python service. It opens its own SQLAlchemy connection as `app_user`
  (least privilege, `20261212000300_app_user_least_privilege.sql`) over a loopback
  address: `docker-compose.yml` binds `127.0.0.1:5432` and the Windows installer runs
  PostgreSQL on `127.0.0.1:5433` (`apps/api/src/pharmaos_api/config.py`, db_host
  default). A production device rejects an explicit `DATABASE_URL` override
  (`config.py:342`) precisely so the connection string cannot be pointed elsewhere.
- The browser never gets a database credential. `apps/web` talks to the API over
  HTTP on loopback; there is no Supabase client, no anon key and no PostgREST URL
  anywhere in the tree (`rg -i 'postgrest|supabase-js|createClient\('` finds none in
  application code).
- The only cloud surface the code touches is Supabase Storage for off-device backups:
  `services/backup_service.py` posts to `{SUPABASE_URL}/storage/v1/object/{bucket}/...`
  with `SUPABASE_ANON_KEY`. It never opens a database connection to the cloud project,
  and the service-role key is documented as cloud-only and never installed on a
  pharmacy device (`CLAUDE.md`, `.env.example`).

## Why there is still a real exposure to close

`supabase/config.toml` says the migrations are applied "identically to the local
PostgreSQL 17 (Docker) and the Supabase cloud project". A Supabase cloud project
publishes the `public` schema through PostgREST and grants `anon` and `authenticated`
on every table it finds there. A project linked from these migrations would therefore
hand prescriptions, patients and stock to anyone holding an anon key - a key that is
designed to sit in a browser bundle.

Row level security is Supabase's answer to that. This schema has none, because it was
never designed to be reached that way: authorization lives in the API's role checks,
not in the database.

## The decision

Remove the reachability instead of adding policies:
`20261220000800_revoke_supabase_anon_authenticated.sql` revokes `anon` and
`authenticated` from the `public` schema, every existing table, sequence, view,
materialized view, foreign table and routine in it, and from the schema's default
privileges. It is guarded on the roles existing, so on a plain PostgreSQL (Docker,
CI, the pharmacy device) it is a no-op, and it is idempotent.

Proved on a scratch database: with the roles created and granted `ALL` on the schema,
`SET ROLE anon; SELECT count(*) FROM users;` succeeded; after the migration it returns
`ERROR: permission denied for table users`, for both `anon` and `authenticated`.

The migration runner does not depend on either role. It connects as the database owner
(`POSTGRES_USER` in compose, the installer's own superuser) and `app_user` holds the
application grants; neither `anon` nor `authenticated` is referenced by any migration
or by the runner.

## What a reviewer should check next time

- If the product ever gains a browser-to-database path, this decision reverses: RLS
  policies become mandatory, and the revoke must be dropped in the same change.
- If a linked cloud project already exists, run the migration against it and confirm
  with `SET ROLE anon; SELECT 1 FROM patients;` that it is refused.
