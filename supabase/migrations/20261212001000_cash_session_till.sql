-- 20261212001000 — the drawer belongs to a till (F-06)
--
-- A cash session recorded WHO (cashier) and WHERE (branch) but not WHICH counter.
-- Two tills on the same branch therefore produced two sessions that the Z report
-- could only tell apart by cashier name — and a shift handed over mid-day, or one
-- cashier working both counters, mixed two drawers into one report. The till
-- registry (…1300) already names the counter, so the session now points at it.
--
-- Nullable on purpose: sessions opened before this migration, and sessions opened
-- by a client the gateway cannot place, keep working and are simply "not tied to
-- a till". The per-till Z report counts them under `unattributed` instead of
-- guessing which counter they belonged to.

ALTER TABLE cash_sessions
    ADD COLUMN IF NOT EXISTS till_id UUID REFERENCES tills(id);

CREATE INDEX IF NOT EXISTS ix_cash_sessions_till
    ON cash_sessions (branch_id, till_id, opened_at DESC);
