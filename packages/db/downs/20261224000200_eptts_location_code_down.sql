DROP INDEX IF EXISTS uq_settings_eda_location_code;

ALTER TABLE settings DROP CONSTRAINT IF EXISTS chk_settings_eda_location_code;

ALTER TABLE settings DROP COLUMN IF EXISTS eda_location_code;
