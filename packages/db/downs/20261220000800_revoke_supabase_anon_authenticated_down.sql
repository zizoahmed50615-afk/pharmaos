-- Undo of the anon/authenticated revoke.
--
-- There is no state to restore on a plain PostgreSQL: neither role exists, so the
-- up migration changed nothing. On a linked Supabase project this puts back the
-- grants Supabase itself would have created (USAGE on public plus ALL on every
-- existing object), which is exactly the exposure the up migration removed - run it
-- only to hand the project back to Supabase's own tooling, never on a live pharmacy.
DO $restore$
DECLARE
    target text;
    obj record;
BEGIN
    FOR target IN
        SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') ORDER BY rolname
    LOOP
        EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', target);

        FOR obj IN
            SELECT c.relkind, n.nspname, c.relname
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
        LOOP
            EXECUTE format(
                'GRANT ALL ON %s %I.%I TO %I',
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
            EXECUTE format('GRANT ALL ON ROUTINE %s TO %I', obj.signature, target);
        END LOOP;
    END LOOP;
END
$restore$;
