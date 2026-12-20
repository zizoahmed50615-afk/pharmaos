-- Down for 20261212001500_cash_session_till_guard.sql
DROP TRIGGER IF EXISTS trg_cash_session_till_immutable ON cash_sessions;
DROP FUNCTION IF EXISTS forbid_closed_session_till_change();
