-- 20261223000300 — audit_event_links: one operation, every record it touched
--
-- Section 3 of the enterprise specification asks for the shared foundation "for recording
-- events and linking operations" to be built first, without changing the order the phases are
-- delivered. This is that foundation, and it is deliberately NOT a second ledger.
--
-- WHAT THE TREE ALREADY HAS, read before writing anything:
--   * audit_logs (20260711000600) — append-only by trigger, TRUNCATE-guarded
--     (20261211002000), hash-chained (20261212000200), sealed into anchors on a cadence.
--     Every audited act already records WHO (actor_user_id + actor_username snapshot),
--     WHEN (created_at), WHY when the writer said so (metadata.reason), and WHAT was acted on
--     (entity_type + entity_id) — one entity per row.
--   * The money and stock documents keep their own seller/creator columns (invoices.created_by,
--     returns.created_by, payments.created_by, cash_sessions.cashier_id).
--   * Beside the ledger the tree also keeps ddi_audit_log, mobile_audit_events and
--     license_clock_events. Those are records of one subsystem each, not general event logs,
--     and this migration does not touch them.
--
-- THE GAP THIS CLOSES IS ONE ROW -> ONE ENTITY. A sale touches an employee, a customer, an
-- invoice, its tender rows and the batches it drew down; the audit row names exactly one of
-- them, so "open this employee and read the whole chain" could only be answered by guessing at
-- metadata keys that each writer spelled differently. The fix is a link table BESIDE the ledger,
-- not a parallel log:
--   * the event itself stays in audit_logs, so the chain, the anchors, the export record and
--     the audit screen keep exactly one source of truth;
--   * a link is a pure projection of a fact already written — it carries no money, no text and
--     no actor of its own, so it cannot disagree with the ledger about what happened;
--   * links are append-only and reference audit_logs(id), so a link with no event behind it is
--     impossible and a link can never be quietly rewritten to point somewhere else.
--
-- WHY THE LINK IS NOT INSIDE metadata. metadata IS hashed by the chain (audit_row_hash covers
-- it), and jsonb is queryable, so links could have lived there. They are a table because a
-- jsonb array of objects has no foreign key, no per-row uniqueness and no index that answers
-- "everything that touched this invoice" without a full scan of the ledger's metadata. The
-- chain still protects the links indirectly: they cannot exist without their event, and the
-- event cannot be edited.
--
-- BACKFILL. Existing rows are linked here (subject + actor), and the same function is left
-- callable so a ledger restored from an older backup can be re-projected without re-running the
-- migration. It is idempotent: it inserts what is missing and touches nothing else.

CREATE TABLE IF NOT EXISTS audit_event_links (
    audit_id     UUID NOT NULL REFERENCES audit_logs(id),
    -- The vocabulary is the product's own: 'employee', 'customer', 'invoice', 'payment',
    -- 'return', 'batch', 'cash_session', 'branch', 'document' ... The check keeps it a slug so
    -- a typo cannot create a second spelling of the same entity type.
    entity_type  VARCHAR(50) NOT NULL,
    entity_id    UUID NOT NULL,
    -- WHAT THIS RECORD WAS TO THE OPERATION. One operation has one actor and at most one
    -- approver, and any number of subjects (the invoice, its payments, the customer). Keeping
    -- the relation is the whole point: "who approved it" and "what it touched" are different
    -- questions about the same event, and one column cannot answer both.
    relation     VARCHAR(20) NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_audit_event_links PRIMARY KEY (audit_id, entity_type, entity_id, relation),
    CONSTRAINT ck_audit_event_link_relation CHECK (
        relation IN ('subject', 'actor', 'approver', 'counterparty', 'source', 'result', 'context')
    ),
    CONSTRAINT ck_audit_event_link_entity_type CHECK (entity_type ~ '^[a-z][a-z0-9_]{1,49}$')
);

COMMENT ON TABLE audit_event_links IS
    'What one audit_logs row touched, and in what role. A projection of the ledger, not a second '
    'ledger: no money, no text, no actor of its own. Read a person or a document back through '
    'these rows (services/timeline_service.py).';
COMMENT ON COLUMN audit_event_links.relation IS
    'actor = who did it; approver = who authorized it; subject = the thing acted on; '
    'counterparty = the other party (a customer, a supplier); source = what it was made from; '
    'result = what it produced; context = a related record the reader needs to make sense of it.';

-- The one query the employee page and every later phase make: everything that touched X,
-- newest first.
CREATE INDEX IF NOT EXISTS ix_audit_event_links_entity
    ON audit_event_links (entity_type, entity_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_audit_event_links_audit ON audit_event_links (audit_id);

-- ============================================================================
-- Append-only, the same way the ledger is (CLAUDE.md: append-only by database
-- constraint, not by application convention).
-- ============================================================================
CREATE OR REPLACE FUNCTION forbid_event_link_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'audit_event_links is append-only';
END;
$$;

DROP TRIGGER IF EXISTS trg_event_links_immutable ON audit_event_links;
CREATE TRIGGER trg_event_links_immutable
    BEFORE UPDATE OR DELETE ON audit_event_links
    FOR EACH ROW EXECUTE FUNCTION forbid_event_link_mutation();

DROP TRIGGER IF EXISTS trg_event_links_no_truncate ON audit_event_links;
CREATE TRIGGER trg_event_links_no_truncate
    BEFORE TRUNCATE ON audit_event_links
    FOR EACH STATEMENT EXECUTE FUNCTION forbid_event_link_mutation();

-- The application role may add a link and read one. It may not rewrite or remove one, and it may
-- not drop the guard: the same defence-in-depth the ledger carries (20261212000300).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT ON audit_event_links TO app_user;
        REVOKE UPDATE, DELETE, TRUNCATE ON audit_event_links FROM app_user;
    END IF;
END;
$$;

-- ============================================================================
-- Backfill: give the rows that already exist their links. Idempotent, and left
-- callable for a ledger restored from an older backup.
-- ============================================================================
CREATE OR REPLACE FUNCTION audit_event_links_backfill(p_limit INTEGER DEFAULT NULL)
RETURNS INTEGER
LANGUAGE plpgsql
AS $$
DECLARE
    inserted INTEGER := 0;
    added    INTEGER;
BEGIN
    -- The subject: what the row says it acted on, where it said it.
    WITH src AS (
        SELECT a.id, a.entity_type, a.entity_id, a.created_at
          FROM audit_logs a
         WHERE a.entity_type IS NOT NULL
           AND a.entity_id IS NOT NULL
           AND a.entity_type ~ '^[a-z][a-z0-9_]{1,49}$'
         LIMIT p_limit
    ), ins AS (
        INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        SELECT src.id, src.entity_type, src.entity_id, 'subject', src.created_at
          FROM src
        ON CONFLICT DO NOTHING
        RETURNING 1
    )
    SELECT count(*) INTO added FROM ins;
    inserted := inserted + added;

    -- The actor: the person the row already names. 'employee' is the vocabulary of the
    -- employee phase; a row written for a system event has no actor and gets no link.
    WITH src AS (
        SELECT a.id, a.actor_user_id, a.created_at
          FROM audit_logs a
         WHERE a.actor_user_id IS NOT NULL
         LIMIT p_limit
    ), ins AS (
        INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation, created_at)
        SELECT src.id, 'employee', src.actor_user_id, 'actor', src.created_at
          FROM src
        ON CONFLICT DO NOTHING
        RETURNING 1
    )
    SELECT count(*) INTO added FROM ins;
    inserted := inserted + added;

    RETURN inserted;
END;
$$;

COMMENT ON FUNCTION audit_event_links_backfill(INTEGER) IS
    'Project the ledger into audit_event_links for rows written before the link table existed. '
    'Idempotent: inserts what is missing, touches nothing else. Returns the number of links added.';

SELECT audit_event_links_backfill();
