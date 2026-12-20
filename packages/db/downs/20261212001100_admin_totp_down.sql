-- Down for 20261212001100_admin_totp.sql
DROP INDEX IF EXISTS ix_user_recovery_codes_user;
DROP TABLE IF EXISTS user_recovery_codes;
DROP TABLE IF EXISTS user_totp;
