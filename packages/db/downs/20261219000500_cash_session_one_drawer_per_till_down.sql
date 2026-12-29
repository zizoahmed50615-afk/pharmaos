-- Down migration for 20261219000500_cash_session_one_drawer_per_till.sql
DROP INDEX IF EXISTS uq_cash_sessions_idempotency_key;
ALTER TABLE cash_sessions
    DROP COLUMN IF EXISTS idempotency_fingerprint,
    DROP COLUMN IF EXISTS idempotency_key;
DROP INDEX IF EXISTS uq_cash_sessions_open_per_till;
