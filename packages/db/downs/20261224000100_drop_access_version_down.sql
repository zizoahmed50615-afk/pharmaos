-- 20261224000100_drop_access_version_down.sql
-- Reverses 20261224000100: puts back a column that nothing reads, because a reversal restores the
-- shape the previous version had and does not pretend the column meant something. Losing nothing:
-- every value it ever held was the default 0.

ALTER TABLE users ADD COLUMN IF NOT EXISTS access_version INTEGER NOT NULL DEFAULT 0;
