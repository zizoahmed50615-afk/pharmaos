-- Reverse of 20991231000000_line_no_pending_receiver_number.
ALTER TABLE invoice_items DROP CONSTRAINT IF EXISTS invoice_items_line_no_positive;
ALTER TABLE return_items DROP CONSTRAINT IF EXISTS return_items_line_no_positive;
ALTER TABLE purchase_items DROP CONSTRAINT IF EXISTS purchase_items_line_no_positive;
ALTER TABLE invoice_items DROP COLUMN IF EXISTS line_no;
ALTER TABLE return_items DROP COLUMN IF EXISTS line_no;
ALTER TABLE purchase_items DROP COLUMN IF EXISTS line_no;
