-- 20261223001900_purchase_receive_guards_down.sql
-- Reverses 20261223001900_purchase_receive_guards.sql.
--
-- IT REFUSES TO DESTROY EVIDENCE. payload_hash is the only record of which payload a
-- receipt key was used for: dropping it while rows carry one erases the answer to "was
-- this receipt the same request?" for every goods-in already recorded, and nothing
-- anywhere else can rebuild it. So the column is dropped only when it is empty, or when
-- the operator says out loud that the receipt history is expendable:
--
--   SET pharmaos.allow_receipt_evidence_loss = 'on';
--   \i 20261223001900_purchase_receive_guards_down.sql
--
-- The quantity cap is removed with the constraint, which is what a reversal means: the
-- rule goes back to living in purchase_service.receive alone. That is a loss of a guard
-- and not a loss of data - rows that already satisfy the constraint keep satisfying it -
-- so it needs no confirmation.
--
-- What this does NOT reverse: the row lock the write path takes (a SELECT ... FOR UPDATE
-- in purchase_service.receive). It is not a schema object, it holds no data, and leaving
-- it in place is the safer direction.

DO $$
DECLARE
    held BIGINT;
BEGIN
    IF to_regclass('public.purchase_receipt_keys') IS NULL THEN
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'purchase_receipt_keys'
          AND column_name = 'payload_hash'
    ) THEN
        RETURN;
    END IF;

    EXECUTE 'SELECT count(*) FROM purchase_receipt_keys WHERE payload_hash IS NOT NULL'
        INTO held;

    IF held > 0
       AND coalesce(current_setting('pharmaos.allow_receipt_evidence_loss', true), '') <> 'on'
    THEN
        RAISE EXCEPTION
            'Refusing to reverse 20261223001900: % purchase_receipt_keys row(s) carry a payload_hash. Dropping the column erases the only record of what each receipt key received. If that history is expendable, run SET pharmaos.allow_receipt_evidence_loss = ''on''; and re-run this file.',
            held;
    END IF;
END
$$;

ALTER TABLE purchase_items
    DROP CONSTRAINT IF EXISTS chk_po_item_qty;

ALTER TABLE purchase_receipt_keys
    DROP CONSTRAINT IF EXISTS chk_receipt_key_payload_hash;

ALTER TABLE purchase_receipt_keys
    DROP COLUMN IF EXISTS payload_hash;
