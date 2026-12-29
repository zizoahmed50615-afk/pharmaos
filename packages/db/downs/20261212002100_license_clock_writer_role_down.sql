-- Down: remove the chain-writer grant and the role, and the license_state UPDATE the
-- activation path needs.
REVOKE UPDATE ON license_state FROM app_user;
REVOKE INSERT ON license_clock_events FROM chain_writer;
REVOKE SELECT (seq, entry_hash, high_water_utc) ON license_clock_events FROM chain_writer;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chain_writer') THEN
        -- A role is cluster-wide, but this migration is per-database: another
        -- database that still grants it (a second environment on the same cluster)
        -- must not make this down migration fail. Revoking above releases THIS
        -- database's dependency; if anything else still depends on the role, leave
        -- it in place and say so — the role holds no grant here any more, so it is
        -- inert rather than dangerous.
        BEGIN
            EXECUTE 'DROP ROLE chain_writer';
        EXCEPTION WHEN dependent_objects_still_exist THEN
            RAISE NOTICE 'chain_writer left in place: another database still references it';
        END;
    END IF;
END
$$;
