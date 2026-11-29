-- New physical counts capture back stock and front partials independently.
ALTER TABLE inventory_counts
    ADD COLUMN workflow TEXT NOT NULL DEFAULT 'single'
    CHECK (workflow IN ('single','back_front'));

ALTER TABLE inventory_count_lines
    ADD COLUMN area TEXT NOT NULL DEFAULT 'single'
    CHECK (area IN ('single','back','front')),
    ADD CONSTRAINT inventory_count_lines_front_location_check
    CHECK (area<>'front' OR (shelf_id IS NULL AND shelf_name='Front'));

ALTER TABLE inventory_count_lines
    DROP CONSTRAINT inventory_count_lines_count_id_product_id_shelf_id_key;
CREATE UNIQUE INDEX inventory_count_lines_shelf_unique
    ON inventory_count_lines(count_id,product_id,shelf_id) NULLS NOT DISTINCT
    WHERE area IN ('single','back');
CREATE UNIQUE INDEX inventory_count_lines_front_unique
    ON inventory_count_lines(count_id,product_id) WHERE area='front';

DROP TRIGGER inventory_counts_guard ON inventory_counts;
DROP TRIGGER inventory_count_lines_guard ON inventory_count_lines;

CREATE FUNCTION inventory_two_pass_count_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='DELETE' OR OLD.state IN ('posted','cancelled') THEN
        RAISE EXCEPTION 'Completed count history cannot be rewritten' USING ERRCODE='23514';
    END IF;
    IF ROW(OLD.id,OLD.business_id,OLD.store_id,OLD.business_date,OLD.started_by,OLD.started_at)
        IS DISTINCT FROM ROW(NEW.id,NEW.business_id,NEW.store_id,NEW.business_date,NEW.started_by,NEW.started_at) THEN
        RAISE EXCEPTION 'Count identity cannot change' USING ERRCODE='23514';
    END IF;
    IF OLD.configuration_hash IS DISTINCT FROM NEW.configuration_hash
        AND NOT (OLD.state='draft' AND NEW.state='draft' AND NEW.version=OLD.version+1) THEN
        RAISE EXCEPTION 'Only draft catalog expansion can update count configuration' USING ERRCODE='23514';
    END IF;
    IF OLD.workflow IS DISTINCT FROM NEW.workflow
        AND NOT (OLD.state='draft' AND NEW.state='draft' AND OLD.workflow='single'
                 AND NEW.workflow='back_front' AND NEW.version=OLD.version+1
                 AND OLD.configuration_hash=NEW.configuration_hash) THEN
        RAISE EXCEPTION 'Only draft two-pass adoption can update count workflow' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION inventory_two_pass_line_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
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
        IF ROW(OLD.id,OLD.business_id,OLD.store_id,OLD.count_id,OLD.product_id,OLD.shelf_id,OLD.shelf_name)
            IS DISTINCT FROM ROW(NEW.id,NEW.business_id,NEW.store_id,NEW.count_id,NEW.product_id,NEW.shelf_id,NEW.shelf_name) THEN
            RAISE EXCEPTION 'Count location cannot change' USING ERRCODE='23514';
        END IF;
        IF OLD.area IS DISTINCT FROM NEW.area AND NOT (OLD.area='single' AND NEW.area='back') THEN
            RAISE EXCEPTION 'Count observation area cannot change' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER inventory_counts_guard BEFORE UPDATE OR DELETE ON inventory_counts
FOR EACH ROW EXECUTE FUNCTION inventory_two_pass_count_guard();
CREATE TRIGGER inventory_count_lines_guard BEFORE INSERT OR UPDATE OR DELETE ON inventory_count_lines
FOR EACH ROW EXECUTE FUNCTION inventory_two_pass_line_guard();

CREATE FUNCTION inventory_two_pass_shape_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM inventory_count_products p
        LEFT JOIN inventory_count_lines l ON l.count_id=p.count_id AND l.product_id=p.product_id
        WHERE p.count_id=NEW.id
        GROUP BY p.count_id,p.product_id
        HAVING (NEW.workflow='single' AND count(*) FILTER (WHERE l.area='single')<>count(l.id))
            OR (NEW.workflow='back_front' AND (count(*) FILTER (WHERE l.area='back')<1
                OR count(*) FILTER (WHERE l.area='front')<>1
                OR count(*) FILTER (WHERE l.area='single')<>0))
    ) THEN
        RAISE EXCEPTION 'Count workflow and observation areas do not match' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;

CREATE CONSTRAINT TRIGGER inventory_counts_two_pass_shape
AFTER INSERT OR UPDATE ON inventory_counts DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION inventory_two_pass_shape_guard();
