-- Revoke the roles Supabase hands every table to.
--
-- PharmaOS never lets a client talk to Postgres. The API connects with its own
-- SQLAlchemy URL as app_user, over loopback (docker-compose binds 127.0.0.1:5432,
-- the installer runs PostgreSQL on 127.0.0.1:5433), and the only cloud surface the
-- code touches is Supabase Storage for backups (backup_service.py posts to
-- /storage/v1/object/... with SUPABASE_URL + SUPABASE_ANON_KEY; it never opens a
-- database connection to the cloud project).
--
-- A Supabase cloud project, however, publishes the public schema through PostgREST
-- and grants anon and authenticated on every table it finds there. A project linked
-- from these migrations would therefore expose prescriptions, patients and stock to
-- anyone holding the anon key, which is a key that ships in a browser bundle by
-- design. Row level security is the Supabase answer to that; this schema has none
-- because it was never meant to be reached that way. The cheaper, honest answer is
-- to remove the reachability: no anon, no authenticated, no PostgREST surface.
--
-- Guarded, because a plain PostgreSQL (Docker, CI, the pharmacy device) has neither
-- role and this migration must be a no-op there. Idempotent: REVOKE of a privilege
-- that is already absent is not an error.

DO $revoke$
DECLARE
    target text;
    obj record;
BEGIN
    FOR target IN
        SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') ORDER BY rolname
    LOOP
        EXECUTE format('REVOKE ALL ON SCHEMA public FROM %I', target);

        FOR obj IN
            SELECT c.relkind, n.nspname, c.relname
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
        LOOP
            EXECUTE format(
                'REVOKE ALL ON %s %I.%I FROM %I',
                CASE obj.relkind
                    WHEN 'S' THEN 'SEQUENCE'
                    WHEN 'v' THEN 'TABLE'
                    WHEN 'm' THEN 'TABLE'
                    WHEN 'f' THEN 'FOREIGN TABLE'
                    ELSE 'TABLE'
                END,
                obj.nspname, obj.relname, target
            );
        END LOOP;

        FOR obj IN
            SELECT p.oid::regprocedure AS signature
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public'
        LOOP
            EXECUTE format('REVOKE ALL ON ROUTINE %s FROM %I', obj.signature, target);
        END LOOP;

        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I', target);
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %I', target);
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM %I', target);
    END LOOP;
END
$revoke$;
