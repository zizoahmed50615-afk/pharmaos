-- 20261223001900 — a goods-in receipt remembers WHAT it received, and the quantity cap
-- belongs to the database rather than to one Python branch.
--
-- WHAT WAS MISSING. purchase_receipt_keys (20261208000200) makes a second Receive with
-- the same key a no-op, which closes the double-click. Two holes were left open, both
-- measured on this tree on 2026-12-23:
--
--   1. THE KEY DID NOT REMEMBER ITS PAYLOAD. The same key arriving with different
--      quantities was answered with the order as it stands: 200, nothing received, and no
--      row anywhere saying the request was dropped. A double-receive whose quantities had
--      been corrected lost the correction and reported success. Every other keyed
--      movement in this tree answers 409 in that case (services/idempotency.py); a
--      goods-in was the exception.
--
--   2. THE CAP LIVED ONLY IN purchase_service.receive, as a cumulative check answering
--      422. A direct UPDATE, a support fix in SQL, a partial restore or a hand-run script
--      never passes through it. Worse, the check could not close the race it looked like
--      it closed: two tills receiving the same order both read qty_received = 0, both
--      passed, and both wrote their own absolute value, so two batches landed and the
--      line recorded one receipt's worth. Measured through the API on the unfixed tree:
--      two concurrent full receipts of a 15-unit order answered [200, 200] and left
--      15.000 recorded against 30 units of stock. The write path now also locks the order
--      row (purchase_service.receive), and this constraint is the floor under both.
--
-- NOT VALID FIRST, THEN VALIDATED WHEN THE DATA IS CLEAN. NOT VALID still enforces the
-- rule on every new or updated row; it only skips the scan of rows that already exist.
-- Older rows may break it, and inventory is never rewritten silently, so they are counted
-- and reported and the constraint stays NOT VALID until somebody reconciles them.
--
-- The hash is the same canonical digest the other movements use
-- (services/idempotency.fingerprint): sha256 over sorted JSON. NULL means the receipt was
-- written before this migration and carries no evidence of its payload, which the service
-- answers as a 409 rather than as a no-op - it cannot prove the request is the same one.

ALTER TABLE purchase_receipt_keys
    ADD COLUMN IF NOT EXISTS payload_hash VARCHAR(64);

COMMENT ON COLUMN purchase_receipt_keys.payload_hash IS
    'sha256 of the canonical receipt payload (order id + the lines the client sent). A key '
    'may only be reused with the same payload; a different one is refused with 409 '
    'E-SYN-001. NULL only on receipts written before 20261223001900.';

ALTER TABLE purchase_receipt_keys
    DROP CONSTRAINT IF EXISTS chk_receipt_key_payload_hash;

ALTER TABLE purchase_receipt_keys
    ADD CONSTRAINT chk_receipt_key_payload_hash
    CHECK (payload_hash IS NULL OR payload_hash ~ '^[0-9a-f]{64}$') NOT VALID;

ALTER TABLE purchase_items
    DROP CONSTRAINT IF EXISTS chk_po_item_qty;

ALTER TABLE purchase_items
    ADD CONSTRAINT chk_po_item_qty
    CHECK (
        qty_ordered > 0
        AND qty_received >= 0
        AND qty_received <= qty_ordered
        AND unit_cost >= 0
    ) NOT VALID;

DO $$
DECLARE
    bad BIGINT;
BEGIN
    SELECT count(*) INTO bad
    FROM purchase_items
    WHERE NOT (qty_ordered > 0 AND qty_received >= 0
               AND qty_received <= qty_ordered AND unit_cost >= 0);

    IF bad = 0 THEN
        ALTER TABLE purchase_items VALIDATE CONSTRAINT chk_po_item_qty;
    ELSE
        RAISE WARNING 'chk_po_item_qty left NOT VALID: % purchase_items row(s) break it. Reconcile them, then run ALTER TABLE purchase_items VALIDATE CONSTRAINT chk_po_item_qty;', bad;
    END IF;

    SELECT count(*) INTO bad
    FROM purchase_receipt_keys
    WHERE payload_hash IS NOT NULL AND payload_hash !~ '^[0-9a-f]{64}$';

    IF bad = 0 THEN
        ALTER TABLE purchase_receipt_keys VALIDATE CONSTRAINT chk_receipt_key_payload_hash;
    ELSE
        RAISE WARNING 'chk_receipt_key_payload_hash left NOT VALID: % purchase_receipt_keys row(s) carry a hash that is not a sha256 hex digest.', bad;
    END IF;
END
$$;
