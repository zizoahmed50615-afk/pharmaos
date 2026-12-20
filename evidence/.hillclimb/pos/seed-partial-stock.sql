-- The rehearsal database could not reach one of the states the council scores.
--
-- Every product in it was either fully stocked or had no valid stock at all, so "the shelf has some
-- and the line asks for more" - the state the shortage sentence exists for - could not be produced.
-- A database that cannot reach a state is a hole in the evidence, so the state is seeded here, in
-- one file, idempotently: running this twice leaves five strips, not ten.
--
-- This is test data. It is not a migration and it must never run against a real branch.
INSERT INTO medication_batches (branch_id, medication_id, batch_number, expiry_date, quantity, purchase_price, status)
SELECT (SELECT id FROM branches ORDER BY created_at LIMIT 1),
       m.id,
       'DEMO-PARTIAL',
       current_date + 300,
       5,
       20.0000,
       'active'
FROM medications m
WHERE m.trade_name_ar = 'أوغمنتين تجريبي ٤٥٧'
  AND NOT EXISTS (
    SELECT 1 FROM medication_batches b
    WHERE b.batch_number = 'DEMO-PARTIAL' AND b.medication_id = m.id
  );

-- A coverable batch, for the states that need the pay dialog to OPEN: every product in the
-- rehearsal database was either fully stocked on expired batches or had no valid stock, so a
-- payable cart could not be built either. Same rule: idempotent, test data only.
INSERT INTO medication_batches (branch_id, medication_id, batch_number, expiry_date, quantity, purchase_price, status)
SELECT (SELECT id FROM branches ORDER BY created_at LIMIT 1),
       m.id,
       'DEMO-COVER',
       current_date + 300,
       50,
       20.0000,
       'active'
FROM medications m
WHERE m.trade_name_ar = 'بنادول تجريبي ٥٠٠'
  AND NOT EXISTS (
    SELECT 1 FROM medication_batches b
    WHERE b.batch_number = 'DEMO-COVER' AND b.medication_id = m.id
  );
