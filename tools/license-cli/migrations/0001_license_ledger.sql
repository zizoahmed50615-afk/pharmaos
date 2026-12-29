-- 0001_license_ledger.sql — the vendor-side issuance ledger (append-only).
--
-- WHERE THIS LIVES. Not on a pharmacy device: this is the owner's record of what
-- was sold. It is applied by `pharmaos-license ledger migrate --dsn …` against a
-- Postgres the owner controls, in its own `license_ledger` schema, so a customer
-- database never carries the vendor's customer list.
--
-- WHY APPEND-ONLY. The ledger answers support questions ("which licence does
-- this pharmacy hold, on which hardware, issued when, expiring when, revoked?")
-- and money questions ("how many paying customers?"). A row that can be edited
-- cannot answer either: the answer would depend on who edited it last. So:
--   * `licences` holds immutable facts of an issuance and is never updated;
--   * every state change is a row in `license_events`;
--   * status is DERIVED (view `license_state`), never stored.
-- The triggers below refuse UPDATE, DELETE and TRUNCATE on both tables for every
-- role, including the owner's. Corrections are new events, which is what an
-- audit trail means.
--
-- SUPERSESSION. A re-issue creates a NEW licence id and appends `re-issued` to
-- the new licence carrying `related_license_id` = the old one. The old row is
-- untouched and reads as `superseded` in the view. Deleting or overwriting it
-- would erase the fact that a device was replaced.

CREATE SCHEMA IF NOT EXISTS license_ledger;

-- ---------------------------------------------------------------------------
-- licences: one row per issued licence. Immutable.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS license_ledger.licences (
    licence_id   TEXT PRIMARY KEY,
    pharmacy_id  TEXT NOT NULL,
    hardware_id  TEXT NOT NULL,
    kid          TEXT NOT NULL,
    edition      TEXT NOT NULL,
    limits       JSONB NOT NULL DEFAULT '{}'::jsonb,
    issued_at    TIMESTAMPTZ NOT NULL,
    expires_at   TIMESTAMPTZ NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT licence_id_shape CHECK (licence_id ~ '^LIC-[0-9]{4}-[0-9]{4,6}$'),
    CONSTRAINT licence_window CHECK (expires_at > issued_at),
    CONSTRAINT licence_kid_present CHECK (length(kid) BETWEEN 1 AND 16),
    CONSTRAINT licence_hardware_present CHECK (length(hardware_id) > 0),
    CONSTRAINT licence_pharmacy_present CHECK (length(pharmacy_id) > 0)
);

CREATE INDEX IF NOT EXISTS licence_pharmacy_idx
    ON license_ledger.licences (pharmacy_id);
CREATE INDEX IF NOT EXISTS licence_kid_idx
    ON license_ledger.licences (kid);

-- ---------------------------------------------------------------------------
-- license_events: append-only log of every state change.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS license_ledger.license_events (
    event_id          BIGSERIAL PRIMARY KEY,
    licence_id        TEXT NOT NULL REFERENCES license_ledger.licences (licence_id),
    event_type        TEXT NOT NULL,
    occurred_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor             TEXT NOT NULL,
    reason            TEXT,
    related_license_id TEXT REFERENCES license_ledger.licences (licence_id),
    data              JSONB NOT NULL DEFAULT '{}'::jsonb,

    CONSTRAINT license_event_type CHECK (
        event_type IN ('issued', 'activated', 're-issued', 'revoked', 'expired')),
    -- A re-issue points at the licence it replaces; nothing else carries a link.
    CONSTRAINT license_event_reissue_link CHECK (
        (event_type = 're-issued'
            AND related_license_id IS NOT NULL
            AND related_license_id <> licence_id)
        OR (event_type <> 're-issued' AND related_license_id IS NULL))
);

CREATE INDEX IF NOT EXISTS license_event_licence_idx
    ON license_ledger.license_events (licence_id, event_id);
CREATE INDEX IF NOT EXISTS license_event_successor_idx
    ON license_ledger.license_events (related_license_id)
    WHERE related_license_id IS NOT NULL;

-- Exactly one `issued` per licence, exactly one `revoked` per licence.
CREATE UNIQUE INDEX IF NOT EXISTS license_event_one_issued
    ON license_ledger.license_events (licence_id) WHERE event_type = 'issued';
CREATE UNIQUE INDEX IF NOT EXISTS license_event_one_revoked
    ON license_ledger.license_events (licence_id) WHERE event_type = 'revoked';

-- ---------------------------------------------------------------------------
-- Append-only enforcement.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION license_ledger.forbid_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION
        'license ledger is append-only: % on % refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation',
              HINT = 'append an event instead of editing history';
END;
$$;

DROP TRIGGER IF EXISTS licences_no_update ON license_ledger.licences;
CREATE TRIGGER licences_no_update
    BEFORE UPDATE OR DELETE ON license_ledger.licences
    FOR EACH ROW EXECUTE FUNCTION license_ledger.forbid_mutation();

DROP TRIGGER IF EXISTS licences_no_truncate ON license_ledger.licences;
CREATE TRIGGER licences_no_truncate
    BEFORE TRUNCATE ON license_ledger.licences
    FOR EACH STATEMENT EXECUTE FUNCTION license_ledger.forbid_mutation();

DROP TRIGGER IF EXISTS license_events_no_update ON license_ledger.license_events;
CREATE TRIGGER license_events_no_update
    BEFORE UPDATE OR DELETE ON license_ledger.license_events
    FOR EACH ROW EXECUTE FUNCTION license_ledger.forbid_mutation();

DROP TRIGGER IF EXISTS license_events_no_truncate ON license_ledger.license_events;
CREATE TRIGGER license_events_no_truncate
    BEFORE TRUNCATE ON license_ledger.license_events
    FOR EACH STATEMENT EXECUTE FUNCTION license_ledger.forbid_mutation();

-- ---------------------------------------------------------------------------
-- Event order: `issued` is first and only once; nothing precedes it.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION license_ledger.guard_event_order()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    has_issued BOOLEAN;
BEGIN
    IF NEW.event_type = 'issued' THEN
        IF EXISTS (SELECT 1 FROM license_ledger.license_events
                   WHERE licence_id = NEW.licence_id) THEN
            RAISE EXCEPTION 'licence % already has events; issued must be first', NEW.licence_id
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSE
        SELECT EXISTS (SELECT 1 FROM license_ledger.license_events
                       WHERE licence_id = NEW.licence_id AND event_type = 'issued')
          INTO has_issued;
        IF NOT has_issued THEN
            RAISE EXCEPTION 'licence % has no issued event; cannot append %',
                NEW.licence_id, NEW.event_type
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS license_events_guard_order ON license_ledger.license_events;
CREATE TRIGGER license_events_guard_order
    BEFORE INSERT ON license_ledger.license_events
    FOR EACH ROW EXECUTE FUNCTION license_ledger.guard_event_order();

-- ---------------------------------------------------------------------------
-- license_state: the derived answer. This view is what support reads.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW license_ledger.license_state AS
SELECT
    l.licence_id,
    l.pharmacy_id,
    l.hardware_id,
    l.kid,
    l.edition,
    l.limits,
    l.issued_at,
    l.expires_at,
    ev.revoked_at,
    ev.revoked_reason,
    ev.activated_at,
    ev.activated_hardware_id,
    ev.event_count,
    sup.successor_licence_id AS superseded_by,
    sup.superseded_at,
    CASE
        WHEN ev.revoked_at IS NOT NULL THEN 'revoked'
        WHEN sup.successor_licence_id IS NOT NULL THEN 'superseded'
        WHEN l.expires_at <= now() THEN 'expired'
        ELSE 'active'
    END AS status,
    GREATEST(0, CEIL(EXTRACT(EPOCH FROM (l.expires_at - now())) / 86400))::INT AS days_remaining
FROM license_ledger.licences l
LEFT JOIN LATERAL (
    SELECT
        min(occurred_at) FILTER (WHERE event_type = 'revoked') AS revoked_at,
        (array_agg(reason ORDER BY event_id) FILTER (WHERE event_type = 'revoked'))[1]
            AS revoked_reason,
        min(occurred_at) FILTER (WHERE event_type = 'activated') AS activated_at,
        (array_agg(data ->> 'hardware_id' ORDER BY event_id)
            FILTER (WHERE event_type = 'activated'))[1] AS activated_hardware_id,
        count(*) AS event_count
    FROM license_ledger.license_events e
    WHERE e.licence_id = l.licence_id
) ev ON TRUE
LEFT JOIN LATERAL (
    SELECT e.licence_id AS successor_licence_id, e.occurred_at AS superseded_at
    FROM license_ledger.license_events e
    WHERE e.event_type = 're-issued' AND e.related_license_id = l.licence_id
    ORDER BY e.event_id DESC
    LIMIT 1
) sup ON TRUE;

COMMENT ON VIEW license_ledger.license_state IS
    'Derived licence status. Never write status anywhere: revoked beats superseded '
    'beats expired, and supersession is read from the successor''s re-issued event.';
