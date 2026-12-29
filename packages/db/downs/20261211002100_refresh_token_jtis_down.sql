-- Down for 20261211002100_refresh_token_jtis.sql
DROP INDEX IF EXISTS idx_refresh_token_jtis_expiry;
DROP INDEX IF EXISTS idx_refresh_token_jtis_user;
DROP TABLE IF EXISTS refresh_token_jtis;
