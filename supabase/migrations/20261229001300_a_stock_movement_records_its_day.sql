-- 20261229001300 — a stock movement records the day it belongs to
--
-- Part 5, row 5.12's other half. The P&L's stock-loss line first read created_at::date, which is a
-- value DERIVED AT READ TIME: it resolves against whatever timezone the connection carries, so
-- correcting a pharmacy's zone - or a session opened under a different setting - re-files last
-- month's write-offs and changes a closed month's profit. Every other document in this product
-- records the day it belongs to at issue for exactly that reason; this makes the movement do the
-- same, from the same rule (pharmacy_today(), which sales and cash sessions already use).
--
-- THE BACKFILL RESOLVES created_at IN THE SESSION'S ZONE, which is what the old cast did and the
-- best available answer for rows that never recorded a day: the session's `timezone` is the
-- pharmacy's zone (config.session_server_settings). It is a one-time reading of history, not a
-- rule the code keeps - from here the column is written, never derived.
--
-- Cheap now and expensive later: on a fresh install this touches nothing, while after launch it
-- would be a backfill over a pharmacy's live history.

ALTER TABLE stock_movements
    ADD COLUMN IF NOT EXISTS business_day DATE;

UPDATE stock_movements
SET business_day = (created_at AT TIME ZONE current_setting('TimeZone'))::date
WHERE business_day IS NULL;

ALTER TABLE stock_movements
    ALTER COLUMN business_day SET NOT NULL,
    ALTER COLUMN business_day SET DEFAULT (now())::date;

CREATE INDEX IF NOT EXISTS ix_stock_movements_branch_business_day
    ON stock_movements (branch_id, business_day);
