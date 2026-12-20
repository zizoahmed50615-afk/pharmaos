-- 20261217000100_eta_seller_block_down.sql
-- Drop the seven ETA seller-block columns from settings. They were added nullable
-- with no default, so nothing but the columns themselves is lost; a branch that had
-- enrolled loses the values it entered and would have to enter them again.
ALTER TABLE settings
    DROP COLUMN IF EXISTS eta_address_building_number,
    DROP COLUMN IF EXISTS eta_address_street,
    DROP COLUMN IF EXISTS eta_address_region_city,
    DROP COLUMN IF EXISTS eta_address_governate,
    DROP COLUMN IF EXISTS eta_address_country,
    DROP COLUMN IF EXISTS eta_activity_code,
    DROP COLUMN IF EXISTS eta_branch_code;
