-- Enough DISTINCT products to make a cart overflow the 390 viewport.
--
-- The rehearsal database had two products, and re-scanning the same barcode merges into one line,
-- so a cart long enough to scroll could not be built at all - which means "one scroll region, and
-- the last row clears the fixed bar" could not be measured either way. A state that cannot be
-- reached is not a state that passes.
--
-- Idempotent: each product is created only if its name_key is absent, and each batch only if its
-- batch_number is absent for that product. Running this twice leaves eight products, not sixteen.
DO $$
DECLARE src uuid; i int; mid uuid; barcode text;
BEGIN
  SELECT id INTO src FROM medications WHERE trade_name_ar = 'بنادول تجريبي ٥٠٠' LIMIT 1;
  IF src IS NULL THEN RAISE EXCEPTION 'source medication missing'; END IF;
  FOR i IN 1..8 LOOP
    barcode := '62240000000' || lpad((30 + i)::text, 2, '0');
    SELECT id INTO mid FROM medications WHERE name_key = 'long cart demo ' || i;
    IF mid IS NULL THEN
      INSERT INTO medications (trade_name, trade_name_ar, scientific_name, manufacturer, category_id,
        drug_class, route, requires_prescription, strength, dosage_form, name_key, is_active)
      SELECT 'Long cart demo ' || i, 'صنف طويل ' || i, scientific_name, manufacturer, category_id,
        drug_class, route, requires_prescription, strength, dosage_form, 'long cart demo ' || i, true
      FROM medications WHERE id = src
      RETURNING id INTO mid;
      INSERT INTO medication_packaging (medication_id, level, unit_id, name_ar, qty_in_parent,
        is_sellable, selling_price, is_default_sale)
      SELECT mid, level, unit_id, name_ar, qty_in_parent, is_sellable, selling_price, is_default_sale
      FROM medication_packaging WHERE medication_id = src;
      INSERT INTO medication_barcodes (medication_id, barcode, packaging_id, is_primary)
      VALUES (mid, barcode, NULL, true);
    END IF;
    INSERT INTO medication_batches (branch_id, medication_id, batch_number, expiry_date, quantity,
      purchase_price, status)
    SELECT (SELECT id FROM branches ORDER BY created_at LIMIT 1), mid, 'DEMO-LONG-' || i,
           current_date + 300, 50, 20.0000, 'active'
    WHERE NOT EXISTS (
      SELECT 1 FROM medication_batches b
      WHERE b.batch_number = 'DEMO-LONG-' || i AND b.medication_id = mid
    );
  END LOOP;
END $$;
