-- Stock resets preserve immutable history while zeroing existing projections.
ALTER TABLE inventory_stock_movements
    DROP CONSTRAINT inventory_stock_movements_kind_check;
ALTER TABLE inventory_stock_movements
    ADD CONSTRAINT inventory_stock_movements_kind_check
    CHECK (kind IN ('opening','count','production','reversal','reset')),
    ADD CONSTRAINT inventory_stock_movements_reset_zero_check
    CHECK (kind<>'reset' OR quantity_after=0);
