-- A role that can append to the clock chain and do nothing else.
--
-- The clock chain is the anti-tamper ledger: app_user is deliberately forbidden
-- INSERT/UPDATE/DELETE on it (20260711002900, 20261212000300), which is right - a
-- serving process that can rewrite its own clock chain is not anti-tamper.
--
-- But activation has to append to it, and it runs in the serving process. Giving that
-- process the OWNER credential would defeat the REVOKE, and a SECURITY DEFINER function
-- would put a second implementation of the hash in SQL where it can drift from the
-- Python one. So the append gets its own role: INSERT on exactly one table, no SELECT,
-- no UPDATE, no DELETE, no access to anything else.
--
-- The grant is spelled out here so a future privilege sweep has to see it and say so.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chain_writer') THEN
        CREATE ROLE chain_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

-- The append is the only thing this role may do. It may read the three columns it
-- needs to compute the next link - the sequence, the previous hash and the clock
-- high-water mark - and NOTHING of the event itself (event_type, origin, observed_at,
-- ref, anomaly_count). So it can write the present and cannot read what happened.
GRANT INSERT ON license_clock_events TO chain_writer;
GRANT SELECT (seq, entry_hash, high_water_utc) ON license_clock_events TO chain_writer;

-- Activation must be able to write its OWN state row. The least-privilege sweep gave
-- app_user INSERT and SELECT on license_state and no UPDATE, so the first activation
-- on a real device failed with "permission denied for table license_state" - a second
-- defect behind the clock-chain one, found only by activating as the serving role.
--
-- Table-level UPDATE rather than a column list: the row is the runtime's own state, and
-- a column list broke activation twice in a row (first external_sync_state, then the
-- columns the boot evaluation writes). What protects this row is not the column list -
-- it is the append-only clock chain above and the signature on the payload.
GRANT UPDATE ON license_state TO app_user;
