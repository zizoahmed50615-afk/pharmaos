-- Restores the three bodies and the two triggers exactly as they were written before
-- 20261226000300: unqualified table references, and the triggers declared ON medication_packaging
-- without a schema. A down that quietly improves the thing it rolls back is not a down, and these
-- bodies are what the rollback target actually shipped - the defect included.

CREATE OR REPLACE FUNCTION assert_purchase_item_totals_are_its_receipts(p_item UUID)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    recorded RECORD;
    summed RECORD;
BEGIN
    SELECT qty_received, bonus_quantity, discount_amount, freight_amount
      INTO recorded
      FROM purchase_items
     WHERE id = p_item;

    IF NOT FOUND THEN
        RETURN;
    END IF;

    SELECT COALESCE(SUM(accepted_quantity), 0) AS accepted,
           COALESCE(SUM(bonus_quantity), 0)    AS bonus,
           COALESCE(SUM(discount_amount), 0)   AS discount,
           COALESCE(SUM(freight_amount), 0)    AS freight
      INTO summed
      FROM purchase_receipt_lines
     WHERE purchase_item_id = p_item;

    IF recorded.qty_received <> summed.accepted THEN
        RAISE EXCEPTION
            'purchase line % records % received but its receipts add up to %: a line''s totals are the sum of its receipts, so the receipt is missing or the line was edited without one',
            p_item, recorded.qty_received, summed.accepted
            USING ERRCODE = 'check_violation';
    END IF;
    IF recorded.bonus_quantity <> summed.bonus THEN
        RAISE EXCEPTION
            'purchase line % records bonus % but its receipts add up to %',
            p_item, recorded.bonus_quantity, summed.bonus
            USING ERRCODE = 'check_violation';
    END IF;
    IF recorded.discount_amount <> summed.discount THEN
        RAISE EXCEPTION
            'purchase line % records discount % but its receipts add up to %',
            p_item, recorded.discount_amount, summed.discount
            USING ERRCODE = 'check_violation';
    END IF;
    IF recorded.freight_amount <> summed.freight THEN
        RAISE EXCEPTION
            'purchase line % records freight % but its receipts add up to %',
            p_item, recorded.freight_amount, summed.freight
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_price_mirror_guard() RETURNS trigger AS $$
DECLARE
    open_price NUMERIC(12,2);
    managed    BOOLEAN;
BEGIN
    IF NEW.selling_price IS NOT DISTINCT FROM OLD.selling_price THEN
        RETURN NEW;
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM catalog_price_versions WHERE packaging_id = NEW.id
    ) INTO managed;

    IF NOT managed THEN
        RETURN NEW;
    END IF;

    SELECT selling_price INTO open_price
    FROM catalog_price_versions
    WHERE packaging_id = NEW.id AND branch_id IS NULL AND superseded_at IS NULL;

    IF open_price IS NULL THEN
        RAISE EXCEPTION
            'E-CAT-006: packaging % is price-managed but has no open catalog price version',
            NEW.id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.selling_price <> open_price THEN
        RAISE EXCEPTION
            'E-CAT-006: selling price of packaging % must be changed by recording a new price version (open version: %)',
            NEW.id, open_price
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION medication_packaging_level_guard() RETURNS trigger AS $$
DECLARE
    pack RECORD;
BEGIN
    IF NEW.price_kind = 'derived_allocation' THEN
        SELECT level, medication_id, price_kind, selling_price, content_in_base_units
          INTO pack
          FROM medication_packaging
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
        IF pack.content_in_base_units <= 1 THEN
            RAISE EXCEPTION
                'E-PACK-002: packaging level % cannot be derived from a pack whose content is not known (%; a pack of one has nothing to split)',
                NEW.id, pack.content_in_base_units
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.selling_price * pack.content_in_base_units > pack.selling_price THEN
            RAISE EXCEPTION
                'E-PACK-003: a pack''s worth of packaging level % costs % (unit % x %), more than the registered pack price %',
                NEW.id,
                NEW.selling_price * pack.content_in_base_units,
                NEW.selling_price,
                pack.content_in_base_units,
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

DROP TRIGGER IF EXISTS trg_medication_packaging_price_mirror ON public.medication_packaging;
CREATE TRIGGER trg_medication_packaging_price_mirror
    BEFORE UPDATE ON medication_packaging
    FOR EACH ROW EXECUTE FUNCTION catalog_price_mirror_guard();

DROP TRIGGER IF EXISTS trg_packaging_level_guard ON public.medication_packaging;
CREATE TRIGGER trg_packaging_level_guard
    BEFORE INSERT OR UPDATE ON medication_packaging
    FOR EACH ROW EXECUTE FUNCTION medication_packaging_level_guard();
