-- An explicit first shelf assignment can locate an unassigned draft observation
-- without rewriting its quantity, measurement, observer or observation time.
CREATE OR REPLACE FUNCTION inventory_two_pass_line_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE count_state TEXT; count_workflow TEXT;
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'Count evidence cannot be rewritten' USING ERRCODE='23514';
    END IF;
    SELECT state,workflow INTO count_state,count_workflow FROM inventory_counts WHERE id=NEW.count_id FOR SHARE;
    IF count_state <> 'draft' THEN
        RAISE EXCEPTION 'Count state does not permit this change' USING ERRCODE='23514';
    END IF;
    IF (count_workflow='single' AND NEW.area<>'single')
       OR (count_workflow='back_front' AND NEW.area='single') THEN
        RAISE EXCEPTION 'Count workflow does not permit this observation area' USING ERRCODE='23514';
    END IF;
    IF TG_OP='UPDATE' THEN
        IF ROW(OLD.id,OLD.business_id,OLD.store_id,OLD.count_id,OLD.product_id)
            IS DISTINCT FROM ROW(NEW.id,NEW.business_id,NEW.store_id,NEW.count_id,NEW.product_id) THEN
            RAISE EXCEPTION 'Count identity cannot change' USING ERRCODE='23514';
        END IF;
        IF ROW(OLD.shelf_id,OLD.shelf_name) IS DISTINCT FROM ROW(NEW.shelf_id,NEW.shelf_name) THEN
            IF NOT (OLD.shelf_id IS NULL AND OLD.shelf_name='Unassigned'
                AND OLD.area IN ('single','back') AND NEW.area=OLD.area
                AND NEW.shelf_id IS NOT NULL AND NEW.version=OLD.version+1
                AND ROW(OLD.quantity,OLD.quantity_kg,OLD.entry,OLD.observed_by,OLD.observed_at)
                    IS NOT DISTINCT FROM ROW(NEW.quantity,NEW.quantity_kg,NEW.entry,NEW.observed_by,NEW.observed_at)
                AND EXISTS (SELECT 1 FROM inventory_shelves s JOIN inventory_shelf_products p
                    ON p.shelf_id=s.id AND p.business_id=s.business_id AND p.store_id=s.store_id
                    WHERE s.id=NEW.shelf_id AND s.business_id=NEW.business_id AND s.store_id=NEW.store_id
                      AND s.name=NEW.shelf_name AND p.product_id=NEW.product_id AND p.active)) THEN
                RAISE EXCEPTION 'Only a first shelf assignment may locate a draft observation' USING ERRCODE='23514';
            END IF;
        END IF;
        IF OLD.area IS DISTINCT FROM NEW.area AND NOT (OLD.area='single' AND NEW.area='back') THEN
            RAISE EXCEPTION 'Count observation area cannot change' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;
