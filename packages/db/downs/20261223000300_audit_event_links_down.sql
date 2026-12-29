-- 20261223000300_audit_event_links_down.sql
-- Reverses 20261223000300_audit_event_links.sql.
--
-- IT DESTROYS NO EVIDENCE, and that is a property of what the table is rather than a hope.
-- audit_event_links is a pure projection of audit_logs: it carries no money, no text and no
-- actor of its own, and every row it holds can be rebuilt from the ledger by
-- audit_event_links_backfill() - which the up migration defines and then runs. So dropping
-- the links loses the projection and not the record, and the re-up re-projects it from the
-- same ledger rows. That is why this reversal needs no confirmation switch, unlike
-- 20261223001900, where the dropped column was the only copy of a fact.
--
-- WHAT IS DROPPED, in the order that works: the table first (its append-only triggers, its
-- two indexes and its grants go with it), then the trigger function, then the backfill
-- function. Dropping the functions first would leave the table's triggers pointing at a
-- function that no longer exists, and PostgreSQL refuses that drop.

DROP TABLE IF EXISTS audit_event_links;

DROP FUNCTION IF EXISTS forbid_event_link_mutation();

DROP FUNCTION IF EXISTS audit_event_links_backfill(INTEGER);
