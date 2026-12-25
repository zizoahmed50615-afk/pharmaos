-- A CHAIN IS A HISTORICAL RECORD: THE SCHEMA IT WAS WRITTEN UNDER IS A PROPERTY OF THE RECORD.
--
-- The event type is a closed Literal, so every new event type meets a validation error in the
-- field, on restored backups and on downgraded installers, and that error reads as a broken chain.
-- This column is the version of the canonical form each row was written under. A build that meets a
-- version it does not know refuses to interpret the chain and enters a named read-only state - it
-- never reports a validation error, never calls the chain tampered, and never computes a shorter
-- trusted window from a newer chain (which would be a downgrade bypass of the anti-rollback work).
--
-- Default 1 is every row that already exists: the v1 canonical form is the one without a version
-- field, so no hash changes and no existing chain is invalidated.
ALTER TABLE license_clock_events
    ADD COLUMN IF NOT EXISTS schema_version integer NOT NULL DEFAULT 1;

ALTER TABLE license_clock_events
    ADD CONSTRAINT chk_clock_event_schema_version CHECK (schema_version >= 1);
