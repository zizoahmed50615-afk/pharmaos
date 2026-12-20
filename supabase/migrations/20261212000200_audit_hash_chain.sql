-- 20261212000200_audit_hash_chain.sql
-- G-02 (master plan v2, item A1): the audit ledger gets a hash chain.
--
-- 20260711000600 made the ledger append-only (no UPDATE, no DELETE) and
-- 20261211002000 closed TRUNCATE. Both are triggers, and a trigger is only as
-- strong as the role that can drop it: the device's own owner role can
-- `ALTER TABLE audit_logs DISABLE TRIGGER USER`, rewrite history and re-enable.
-- What that role cannot do is rewrite history AND leave a consistent chain: each
-- row commits to the row before it, so removing or editing one row breaks every
-- hash after it, and `audit_chain_verify()` names the first break.
--
-- Shape:
--   chain_seq  dense, gap-free position in the chain (sequence, assigned on insert)
--   prev_hash  the row_hash of the previous link ('0'*64 for the first row)
--   row_hash   sha256 over the row's own fields + prev_hash
-- The canonical string is built by audit_row_hash() from typed fields, so the
-- hash does not depend on column order, locale or jsonb formatting (jsonb::text
-- is normalised by PostgreSQL itself).
--
-- Concurrency: a BEFORE INSERT trigger takes a transaction-scoped advisory lock
-- before reading the tail, so two concurrent writers cannot both chain onto the
-- same predecessor. Audit volume on a single device is tiny; correctness wins.
--
-- Existing rows are chained here, in (created_at, id) order, with the append-only
-- trigger disabled for the length of this migration's own transaction.

ALTER TABLE audit_logs
    ADD COLUMN IF NOT EXISTS chain_seq BIGINT,
    ADD COLUMN IF NOT EXISTS prev_hash TEXT,
    ADD COLUMN IF NOT EXISTS row_hash  TEXT;

CREATE SEQUENCE IF NOT EXISTS audit_logs_chain_seq;

CREATE OR REPLACE FUNCTION audit_row_hash(
    p_seq          BIGINT,
    p_id           UUID,
    p_action       VARCHAR,
    p_actor_user   UUID,
    p_actor_name   VARCHAR,
    p_branch       UUID,
    p_entity_type  VARCHAR,
    p_entity_id    UUID,
    p_ip           INET,
    p_metadata     JSONB,
    p_created_at   TIMESTAMPTZ,
    p_prev_hash    TEXT
) RETURNS TEXT AS $$
    SELECT encode(
        digest(
            concat_ws('|',
                p_seq::text,
                p_id::text,
                p_action,
                COALESCE(p_actor_user::text, ''),
                COALESCE(p_actor_name, ''),
                COALESCE(p_branch::text, ''),
                COALESCE(p_entity_type, ''),
                COALESCE(p_entity_id::text, ''),
                COALESCE(host(p_ip), ''),
                COALESCE(p_metadata::text, '{}'),
                to_char(p_created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'),
                p_prev_hash
            ),
            'sha256'
        ),
        'hex'
    );
$$ LANGUAGE sql IMMUTABLE;

-- Backfill: chain the rows that already exist, oldest first.
DO $$
DECLARE
    r        RECORD;
    v_prev   TEXT := repeat('0', 64);
    v_seq    BIGINT := 0;
    v_hash   TEXT;
BEGIN
    ALTER TABLE audit_logs DISABLE TRIGGER USER;
    FOR r IN SELECT * FROM audit_logs ORDER BY created_at, id LOOP
        v_seq := v_seq + 1;
        v_hash := audit_row_hash(v_seq, r.id, r.action, r.actor_user_id, r.actor_username,
                                 r.branch_id, r.entity_type, r.entity_id, r.ip_address,
                                 r.metadata, r.created_at, v_prev);
        UPDATE audit_logs
           SET chain_seq = v_seq, prev_hash = v_prev, row_hash = v_hash
         WHERE id = r.id;
        v_prev := v_hash;
    END LOOP;
    PERFORM setval('audit_logs_chain_seq', GREATEST(v_seq, 1), v_seq > 0);
    ALTER TABLE audit_logs ENABLE TRIGGER USER;
END;
$$;

ALTER TABLE audit_logs
    ALTER COLUMN chain_seq SET NOT NULL,
    ALTER COLUMN prev_hash SET NOT NULL,
    ALTER COLUMN row_hash  SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_audit_logs_chain_seq ON audit_logs (chain_seq);

CREATE OR REPLACE FUNCTION audit_chain_append() RETURNS trigger AS $$
DECLARE
    v_prev TEXT;
BEGIN
    -- One writer at a time: two concurrent inserts must not chain onto the same
    -- predecessor and silently fork the ledger.
    PERFORM pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'));
    SELECT row_hash INTO v_prev FROM audit_logs ORDER BY chain_seq DESC LIMIT 1;
    NEW.chain_seq := nextval('audit_logs_chain_seq');
    NEW.prev_hash := COALESCE(v_prev, repeat('0', 64));
    NEW.row_hash := audit_row_hash(NEW.chain_seq, NEW.id, NEW.action, NEW.actor_user_id,
                                   NEW.actor_username, NEW.branch_id, NEW.entity_type,
                                   NEW.entity_id, NEW.ip_address, NEW.metadata,
                                   NEW.created_at, NEW.prev_hash);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_chain_append
    BEFORE INSERT ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION audit_chain_append();

-- Verify walks the chain in order and reports every row whose link or hash does
-- not hold. An empty result is the healthy state; the owner-facing health screen
-- and the support bundle both call this.
CREATE OR REPLACE FUNCTION audit_chain_verify()
RETURNS TABLE (chain_seq BIGINT, id UUID, problem TEXT) AS $$
DECLARE
    r          RECORD;
    v_prev     TEXT := repeat('0', 64);
    v_expected BIGINT := 0;
    v_hash     TEXT;
BEGIN
    FOR r IN SELECT * FROM audit_logs ORDER BY chain_seq LOOP
        v_expected := v_expected + 1;
        IF r.chain_seq <> v_expected THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := format('gap: expected position %s', v_expected);
            RETURN NEXT;
        END IF;
        IF r.prev_hash <> v_prev THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := 'broken link: prev_hash does not match the previous row';
            RETURN NEXT;
        END IF;
        v_hash := audit_row_hash(r.chain_seq, r.id, r.action, r.actor_user_id, r.actor_username,
                                 r.branch_id, r.entity_type, r.entity_id, r.ip_address,
                                 r.metadata, r.created_at, r.prev_hash);
        IF r.row_hash <> v_hash THEN
            chain_seq := r.chain_seq; id := r.id;
            problem := 'hash mismatch: the row content changed after it was written';
            RETURN NEXT;
        END IF;
        v_prev := r.row_hash;
    END LOOP;
END;
$$ LANGUAGE plpgsql STABLE;
