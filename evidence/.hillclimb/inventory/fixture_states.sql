\set ON_ERROR_STOP on
\set branch '''5e1edaea-1f75-40f9-a795-0b6e9c55d131'''
BEGIN;

DROP TABLE IF EXISTS fx_role;
CREATE TEMP TABLE fx_role AS
SELECT bi.medication_id,
       row_number() OVER (ORDER BY m.name_key, bi.medication_id) AS rn
FROM branch_inventory bi
JOIN medications m ON m.id = bi.medication_id
WHERE bi.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND bi.is_deleted = false;

ALTER TABLE fx_role ADD COLUMN role text;
UPDATE fx_role SET role = CASE
  WHEN rn IN (1,2) THEN 'depleted'
  WHEN rn IN (3,4) THEN 'low'
  WHEN rn = 5 THEN 'expired_batch'
  WHEN rn = 6 THEN 'quarantined_batch'
  WHEN rn IN (7,8) THEN 'expiring_soon'
  WHEN rn IN (9,10,11) THEN 'no_threshold'
  ELSE 'active' END;

-- 1. reorder policy: 12 everywhere except the three rows deliberately left unset
UPDATE branch_inventory bi SET reorder_point = 12
FROM fx_role f WHERE f.medication_id = bi.medication_id
  AND bi.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131'
  AND f.role <> 'no_threshold';
UPDATE branch_inventory bi SET reorder_point = NULL, min_stock_level = 0
FROM fx_role f WHERE f.medication_id = bi.medication_id
  AND bi.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131'
  AND f.role = 'no_threshold';

-- 1b. four rows take their threshold from the floor (min level), not the trigger, so the row
-- names the other field the brief's settled decision describes
UPDATE branch_inventory bi SET reorder_point = NULL, min_stock_level = 8
FROM fx_role f WHERE f.medication_id = bi.medication_id
  AND bi.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131'
  AND f.rn IN (12,13,14,15);

-- 2. healthy rows: clear any expiry inside 90 days, lift any quantity to a healthy band
UPDATE medication_batches mb SET expiry_date = DATE '2026-12-19' + ((120 + (f.rn * 7) % 200)::int)
FROM fx_role f
WHERE f.medication_id = mb.medication_id AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131'
  AND f.role IN ('active','no_threshold','depleted') AND mb.is_deleted = false AND mb.batch_number NOT LIKE 'FX-%';
UPDATE medication_batches mb
SET quantity = (ARRAY[18,24,36,60,120,240])[(1 + (f.rn % 6))::int]
FROM fx_role f
WHERE f.medication_id = mb.medication_id AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131'
  AND f.role IN ('active','no_threshold') AND mb.is_deleted = false AND mb.batch_number NOT LIKE 'FX-%'
  AND mb.quantity <= 12;

-- 3. depleted: nothing on the shelf
UPDATE medication_batches mb SET quantity = 0
FROM fx_role f WHERE f.medication_id = mb.medication_id
  AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND f.role = 'depleted' AND mb.is_deleted = false;

-- 3b. the two empty batches carry the depleted status, so the operations report's depleted row
-- and the two depleted rows on the stock tab are the same two rows (the seed leaves an empty
-- batch 'active', which is why the report read 0 while the stock tab read two depleted)
UPDATE medication_batches mb SET status = 'depleted'
FROM fx_role f WHERE f.medication_id = mb.medication_id
  AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND f.role = 'depleted' AND mb.is_deleted = false;

-- 4. low: above zero, under the 12 threshold
UPDATE medication_batches mb SET quantity = CASE f.rn WHEN 3 THEN 4 ELSE 6 END,
       expiry_date = DATE '2026-12-19' + 150
FROM fx_role f WHERE f.medication_id = mb.medication_id
  AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND f.role = 'low' AND mb.is_deleted = false;

-- 5. expired batch (one dead batch beside a healthy one)
UPDATE medication_batches mb SET expiry_date = DATE '2026-12-14', quantity = 20
FROM fx_role f WHERE f.medication_id = mb.medication_id
  AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND f.role = 'expired_batch'
  AND mb.is_deleted = false AND mb.batch_number NOT LIKE 'FX-%';
INSERT INTO medication_batches (id, branch_id, medication_id, batch_number, expiry_date, quantity, purchase_price, status, received_at, is_deleted, sync_version, created_at, updated_at)
SELECT gen_random_uuid(), '5e1edaea-1f75-40f9-a795-0b6e9c55d131', f.medication_id, 'FX-EXP-1', DATE '2027-07-01', 40, 10, 'active', now(), false, 1, now(), now()
FROM fx_role f WHERE f.role = 'expired_batch'
  AND NOT EXISTS (SELECT 1 FROM medication_batches x WHERE x.medication_id = f.medication_id AND x.batch_number = 'FX-EXP-1');

-- 6. quarantined batch (one held back beside a healthy one)
UPDATE medication_batches mb SET status = 'quarantined', quantity = 15
FROM fx_role f WHERE f.medication_id = mb.medication_id
  AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND f.role = 'quarantined_batch'
  AND mb.is_deleted = false AND mb.batch_number NOT LIKE 'FX-%';
INSERT INTO medication_batches (id, branch_id, medication_id, batch_number, expiry_date, quantity, purchase_price, status, received_at, is_deleted, sync_version, created_at, updated_at)
SELECT gen_random_uuid(), '5e1edaea-1f75-40f9-a795-0b6e9c55d131', f.medication_id, 'FX-QUA-1', DATE '2027-07-01', 30, 10, 'active', now(), false, 1, now(), now()
FROM fx_role f WHERE f.role = 'quarantined_batch'
  AND NOT EXISTS (SELECT 1 FROM medication_batches x WHERE x.medication_id = f.medication_id AND x.batch_number = 'FX-QUA-1');

-- 7. expiring inside 30 days
UPDATE medication_batches mb SET expiry_date = CASE f.rn WHEN 7 THEN DATE '2026-12-29' ELSE DATE '2027-01-05' END,
       quantity = CASE f.rn WHEN 7 THEN 40 ELSE 60 END
FROM fx_role f WHERE f.medication_id = mb.medication_id
  AND mb.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND f.role = 'expiring_soon'
  AND mb.is_deleted = false AND mb.batch_number NOT LIKE 'FX-%';

-- 8. cached_quantity mirrors sellable stock (active, unexpired, not deleted)
UPDATE branch_inventory bi
SET cached_quantity = COALESCE((SELECT sum(mb.quantity) FROM medication_batches mb
     WHERE mb.medication_id = bi.medication_id AND mb.branch_id = bi.branch_id
       AND mb.is_deleted = false AND mb.status = 'active' AND mb.expiry_date >= DATE '2026-12-19'), 0)
WHERE bi.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131';

COMMIT;

\echo '--- role map (what the fixture is claiming)'
SELECT f.role, count(*) AS rows, min(m.name_key) AS first_name_key
FROM fx_role f JOIN medications m ON m.id = f.medication_id GROUP BY f.role ORDER BY 2 DESC;
\echo '--- state check'
SELECT CASE WHEN bi.cached_quantity = 0 THEN 'depleted'
            WHEN bi.cached_quantity <= COALESCE(NULLIF(bi.reorder_point,0),NULLIF(bi.min_stock_level,0),0) THEN 'low'
            ELSE 'active' END AS state, count(*)
FROM branch_inventory bi WHERE bi.branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' GROUP BY 1 ORDER BY 2 DESC;
\echo '--- batch states'
SELECT status, CASE WHEN expiry_date < DATE '2026-12-19' THEN 'expired'
                    WHEN expiry_date < DATE '2026-12-19' + 30 THEN 'within_30'
                    WHEN expiry_date < DATE '2026-12-19' + 60 THEN 'within_60'
                    WHEN expiry_date < DATE '2026-12-19' + 90 THEN 'within_90'
                    ELSE 'later' END AS window, count(*)
FROM medication_batches WHERE branch_id = '5e1edaea-1f75-40f9-a795-0b6e9c55d131' AND is_deleted = false GROUP BY 1,2 ORDER BY 1,2;
