-- Item products may carry an exact kg-per-item reference while stock remains
-- canonical in items. Counts freeze that reference and preserve submitted mass.
ALTER TABLE inventory_products
    ADD COLUMN weight_per_each_kg NUMERIC,
    ADD CONSTRAINT inventory_product_each_weight_valid CHECK (
        weight_per_each_kg IS NULL OR (
            base_unit='each' AND weight_per_each_kg>0
            AND weight_per_each_kg<=999999999.999999999
            AND scale(weight_per_each_kg)<=9));

ALTER TABLE inventory_count_products
    ADD COLUMN weight_per_each_kg NUMERIC,
    ADD CONSTRAINT inventory_count_product_each_weight_valid CHECK (
        weight_per_each_kg IS NULL OR (
            base_unit='each' AND weight_per_each_kg>0
            AND weight_per_each_kg<=999999999.999999999
            AND scale(weight_per_each_kg)<=9));

ALTER TABLE inventory_count_lines
    ADD COLUMN quantity_kg NUMERIC,
    ADD CONSTRAINT inventory_count_line_mass_valid CHECK (
        quantity_kg IS NULL OR (
            quantity IS NOT NULL AND quantity_kg>=0
            AND quantity_kg<=999999999999999999999999.999999999
            AND scale(quantity_kg)<=9));

CREATE OR REPLACE FUNCTION inventory_count_products_reconciliation_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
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
       (ROW(OLD.name,OLD.sku,OLD.container_amount,OLD.weight_per_each_kg,OLD.packages)
        IS DISTINCT FROM ROW(NEW.name,NEW.sku,NEW.container_amount,NEW.weight_per_each_kg,NEW.packages)
        AND NEW.product_version <= OLD.product_version) THEN
        RAISE EXCEPTION 'Count product refresh requires a newer catalog version' USING ERRCODE='23514';
    END IF;
    IF ROW(OLD.container_amount,OLD.weight_per_each_kg,OLD.packages)
       IS DISTINCT FROM ROW(NEW.container_amount,NEW.weight_per_each_kg,NEW.packages) THEN
        SELECT EXISTS(SELECT 1 FROM inventory_count_lines
            WHERE count_id=OLD.count_id AND product_id=OLD.product_id AND quantity IS NOT NULL)
            INTO has_observation;
        IF has_observation AND NOT (
            OLD.container_amount IS NOT DISTINCT FROM NEW.container_amount
            AND OLD.packages IS NOT DISTINCT FROM NEW.packages
            AND OLD.weight_per_each_kg IS NULL AND NEW.weight_per_each_kg IS NOT NULL) THEN
            RAISE EXCEPTION 'Observed count references cannot change' USING ERRCODE='23514';
        END IF;
        UPDATE inventory_count_lines SET version=version+1
            WHERE count_id=OLD.count_id AND product_id=OLD.product_id;
    END IF;
    RETURN NEW;
END $$;
