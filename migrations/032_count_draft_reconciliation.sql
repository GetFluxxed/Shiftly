-- Compatible catalog metadata may be reconciled into draft counts without
-- rewriting observations or completed history.
DROP TRIGGER inventory_count_products_guard ON inventory_count_products;

CREATE FUNCTION inventory_count_products_reconciliation_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE count_state TEXT; has_observation BOOLEAN;
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'Count evidence cannot be rewritten' USING ERRCODE='23514';
    END IF;
    SELECT state INTO count_state FROM inventory_counts WHERE id=NEW.count_id FOR SHARE;
    IF count_state <> 'draft' THEN
        RAISE EXCEPTION 'Count state does not permit this change' USING ERRCODE='23514';
    END IF;
    IF TG_OP='INSERT' THEN RETURN NEW; END IF;
    IF ROW(OLD.business_id,OLD.store_id,OLD.count_id,OLD.product_id,OLD.base_unit,
           OLD.previous_quantity,OLD.previous_count_id,OLD.previous_stock_version)
       IS DISTINCT FROM
       ROW(NEW.business_id,NEW.store_id,NEW.count_id,NEW.product_id,NEW.base_unit,
           NEW.previous_quantity,NEW.previous_count_id,NEW.previous_stock_version) THEN
        RAISE EXCEPTION 'Count product identity and baseline cannot change' USING ERRCODE='23514';
    END IF;
    IF NEW.product_version < OLD.product_version OR
       (ROW(OLD.name,OLD.sku,OLD.container_amount,OLD.packages)
        IS DISTINCT FROM ROW(NEW.name,NEW.sku,NEW.container_amount,NEW.packages)
        AND NEW.product_version <= OLD.product_version) THEN
        RAISE EXCEPTION 'Count product refresh requires a newer catalog version' USING ERRCODE='23514';
    END IF;
    IF ROW(OLD.container_amount,OLD.packages) IS DISTINCT FROM ROW(NEW.container_amount,NEW.packages) THEN
        SELECT EXISTS(SELECT 1 FROM inventory_count_lines
            WHERE count_id=OLD.count_id AND product_id=OLD.product_id AND quantity IS NOT NULL)
            INTO has_observation;
        IF has_observation THEN
            RAISE EXCEPTION 'Observed count references cannot change' USING ERRCODE='23514';
        END IF;
        UPDATE inventory_count_lines SET version=version+1
            WHERE count_id=OLD.count_id AND product_id=OLD.product_id;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER inventory_count_products_guard
BEFORE INSERT OR UPDATE OR DELETE ON inventory_count_products
FOR EACH ROW EXECUTE FUNCTION inventory_count_products_reconciliation_guard();
