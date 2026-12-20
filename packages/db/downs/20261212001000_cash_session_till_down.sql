-- Down for 20261212001000_cash_session_till.sql
DROP INDEX IF EXISTS ix_cash_sessions_till;
ALTER TABLE cash_sessions DROP COLUMN IF EXISTS till_id;
