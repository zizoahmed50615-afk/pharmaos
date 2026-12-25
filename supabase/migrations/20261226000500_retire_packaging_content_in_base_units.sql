-- 20261226000500 - retire medication_packaging.content_in_base_units
--
-- THE COLUMN WAS WRONG AFTER A DATE AND LOOKED RIGHT BEFORE IT. 20261223001400 added the levels and
-- backfilled this column for the packaging rows that existed then. Every row created afterwards kept
-- the column's default of 1.000 whatever its own qty_in_parent chain said - so a box of 30 read as one
-- tablet to anything that trusted it. The purchasing engine multiplied on-order quantities by it
-- (fixed at b35b6d2c, by deriving instead), the receipt path chose the stock ledger over it, and
-- catalog_price_service read it in a raw SELECT to price derived levels. A denormalised factor that is
-- silently wrong after a date is a trap with a specific shape: it looks like a number, it is named like
-- the right number, and it is right on every row somebody checked.
--
-- WHY DROP RATHER THAN MAINTAIN. No pharmacy runs this product yet (the owner confirmed 19 Dec 2026),
-- so there is no data to migrate and no compatibility burden - and that is not a reason to leave the
-- trap in place, it is the reason it is cheap to remove now. A trigger that maintained the column would
-- be a second place that can fall behind, and the next reader would still have to know not to trust it.
-- Where a stored factor is genuinely needed, the derivation already exists: catalog_service.pack_factor
-- over the medication's own levels, called at the point of use.
--
-- ROWS CREATED BEFORE THIS MIGRATION ARE UNTOUCHED. Nothing is rewritten, nothing is backfilled, no
-- row is read or written here. That is safe precisely because the column carried no fact the chain does
-- not: every value it held is recomputable from qty_in_parent, and the code that needs the number now
-- computes it. The rows exist and keep existing; what goes is a stored copy of an answer.

ALTER TABLE medication_packaging DROP COLUMN IF EXISTS content_in_base_units;  -- allow-destructive: the column is the defect this migration is named for; its values are recomputable from qty_in_parent and the down restores it

COMMENT ON TABLE medication_packaging IS
    'Packaging levels for a medication. The base-unit factor is DERIVED (catalog_service.pack_factor '
    'over qty_in_parent), never stored: content_in_base_units was dropped by 20261226000500 because it '
    'was silently 1.000 for every row created after 20261223001400.';

-- THE TRIGGER THAT READ IT, REWRITTEN TO DERIVE. medication_packaging_level_guard() (last defined by
-- 20261226000300) read the pack's content_in_base_units to refuse a derived level whose pack's worth
-- costs more than the pack. Dropping the column would have left a function that raises
-- "column does not exist" on every insert of a derived level - and the Python-side grep could not see
-- it, because the reader lives in the database. The derivation is the same one catalog_service.pack_factor
-- makes: the product of qty_in_parent over the DEEPER levels of the same medicine, NULL when any of
-- them is unrecorded (which is "not stated", and the guard refuses it as before).
CREATE OR REPLACE FUNCTION medication_packaging_level_guard() RETURNS trigger AS $$
DECLARE
    pack RECORD;
    deeper RECORD;
    content NUMERIC;
BEGIN
    IF NEW.price_kind = 'derived_allocation' THEN
        SELECT level, medication_id, price_kind, selling_price
          INTO pack
          FROM public.medication_packaging
         WHERE id = NEW.derived_from_packaging_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % is derived from a pack that does not exist',
                NEW.id
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.medication_id IS DISTINCT FROM NEW.medication_id THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % is derived from a pack of another medicine',
                NEW.id
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.price_kind <> 'registered_pack' THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % must be derived from a REGISTERED PACK, not from a level of kind %',
                NEW.id, pack.price_kind
                USING ERRCODE = 'check_violation';
        END IF;
        IF pack.level >= NEW.level THEN
            RAISE EXCEPTION
                'E-PACK-001: packaging level % must be derived from a shallower level (% is not)',
                NEW.id, pack.level
                USING ERRCODE = 'check_violation';
        END IF;
        -- THE ROW BEING INSERTED IS PART OF THE PACK'S CONTENT, because the pack's content IS the
        -- product over the levels deeper than it - and on the insert of the first derived level that
        -- level is the row in hand, not a row already in the table. Without this the guard read an
        -- empty set as a product of one and refused every derived level (measured on the QA cluster,
        -- 25 Dec 2026: E-PACK-002 on a box of 24).
        content := 1;
        FOR deeper IN
            SELECT qty_in_parent
              FROM public.medication_packaging
             WHERE medication_id = pack.medication_id
               AND level > pack.level
               AND NOT is_deleted
               -- THE ROW IN HAND IS COUNTED ONCE, BELOW. On an UPDATE it is already in the table, so
               -- counting it here as well multiplied a box of 24 by itself and the guard refused a
               -- correct level (measured on the QA cluster: 576 against a pack price of 24.00).
               AND id <> NEW.id
        LOOP
            IF deeper.qty_in_parent IS NULL THEN
                content := NULL;
                EXIT;
            END IF;
            content := content * deeper.qty_in_parent;
        END LOOP;
        IF content IS NOT NULL AND NEW.level > pack.level THEN
            IF NEW.qty_in_parent IS NULL THEN
                content := NULL;
            ELSE
                content := content * NEW.qty_in_parent;
            END IF;
        END IF;
        IF content IS NULL OR content <= 1 THEN
            RAISE EXCEPTION
                'E-PACK-002: packaging level % cannot be derived from a pack whose content is not known (%; a pack of one has nothing to split)',
                NEW.id, content
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.selling_price * content > pack.selling_price THEN
            RAISE EXCEPTION
                'E-PACK-003: a pack''s worth of packaging level % costs % (unit % x %), more than the registered pack price %',
                NEW.id,
                NEW.selling_price * content,
                NEW.selling_price,
                content,
                pack.selling_price
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.derived_from_packaging_id IS NOT NULL THEN
        RAISE EXCEPTION
            'E-PACK-001: packaging level % names a pack it is derived from but is not marked derived',
            NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
