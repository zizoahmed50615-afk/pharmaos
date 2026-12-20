-- THE DEMO CATALOGUE WAS TOO THIN TO REACH THE STATES THE PRODUCT SUPPORTS.
-- The skeleton seed makes ONE product with a barcode, so `cart-two-lines` could not be built and both
-- the partial-stock and long-cart seeds matched nothing - three measurement passes died on that. A
-- state that only exists in a test fixture is a state nobody has ever seen work.
--
-- Three more products, cloned from the skeleton one across all four tables, idempotent by trade name:
-- distinct barcodes, different pack factors, and stock levels that reach a shortage, a partial shelf
-- and a covered sale. Plus an open cash shift, because a session with no shift cannot test a stock
-- warning and that has now cost two passes.
BEGIN;

CREATE TEMP TABLE _new_meds ON COMMIT DROP AS
SELECT gen_random_uuid() AS id, v.name
FROM (VALUES ('ديمو أموكسيسيلين ١٠٠'), ('ديمو ميتفورمين ٢٠٠'), ('ديمو أوميبرازول ٣٠٠')) AS v(name)
WHERE NOT EXISTS (SELECT 1 FROM medications m WHERE m.trade_name = v.name);

INSERT INTO medications (id, trade_name, name_key, is_medicine, is_active, is_deleted,
                         controlled_substance, is_cold_chain, requires_prescription,
                         sync_version, created_at, updated_at)
SELECT n.id, n.name, lower(n.name), s.is_medicine, true, false,
       false, false, false, 0, now(), now()
FROM _new_meds n
CROSS JOIN (SELECT is_medicine FROM medications WHERE id = (SELECT medication_id FROM medication_barcodes LIMIT 1)) s;

-- Same three levels, different factors: one is 1:10 and one is 1:12, so both pack factors appear.
INSERT INTO medication_packaging (medication_id, level, unit_id, name_ar, qty_in_parent,
                                  selling_price, is_sellable, is_default_sale)
SELECT n.id, p.level, p.unit_id, p.name_ar,
       CASE WHEN n.name LIKE '%أوميبرازول%' AND p.level = 3 THEN 12 ELSE p.qty_in_parent END,
       p.selling_price, p.is_sellable, p.is_default_sale
FROM _new_meds n
CROSS JOIN (SELECT level, unit_id, name_ar, qty_in_parent, selling_price, is_sellable, is_default_sale
            FROM medication_packaging
            WHERE medication_id = (SELECT medication_id FROM medication_barcodes LIMIT 1)) p;

-- The barcode is linked to the default-sale level. A barcode with no packaging row still scans in
-- the POS, but it leaves the line with no level to price, so the link is part of the seed rather
-- than something a later pass adds by hand.
INSERT INTO medication_barcodes (medication_id, packaging_id, barcode, is_primary)
SELECT n.id,
       (SELECT p.id FROM medication_packaging p
        WHERE p.medication_id = n.id AND p.is_default_sale LIMIT 1),
       v.bc, true
FROM _new_meds n
JOIN (VALUES ('ديمو أموكسيسيلين ١٠٠', '6224000000917'),
             ('ديمو ميتفورمين ٢٠٠',   '6224000000924'),
             ('ديمو أوميبرازول ٣٠٠',  '6224000000931')) AS v(name, bc) ON v.name = n.name;

-- Stock that reaches the states: one covered, one partial (a few on the shelf), one short.
INSERT INTO medication_batches (branch_id, medication_id, batch_number, expiry_date, quantity, purchase_price)
SELECT (SELECT id FROM branches ORDER BY created_at LIMIT 1), n.id, 'DEMO-' || v.tag,
       current_date + 300, v.qty, 20.0000
FROM _new_meds n
JOIN (VALUES ('ديمو أموكسيسيلين ١٠٠', 'AMOX', 240),
             ('ديمو ميتفورمين ٢٠٠',   'METF', 24),
             ('ديمو أوميبرازول ٣٠٠',  'OMEP', 6)) AS v(name, tag, qty) ON v.name = n.name;

-- A session with no shift cannot test a stock warning.
INSERT INTO cash_sessions (branch_id, cashier_id, opening_float, status, opened_at)
SELECT (SELECT id FROM branches ORDER BY created_at LIMIT 1),
       (SELECT id FROM users WHERE username = 'admin' LIMIT 1),
       0, 'open', now()
WHERE NOT EXISTS (SELECT 1 FROM cash_sessions WHERE status = 'open');

COMMIT;
