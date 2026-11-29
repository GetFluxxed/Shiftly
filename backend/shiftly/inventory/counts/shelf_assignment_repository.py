"""Persistence for assigning an existing unassigned draft observation."""


class ShelfAssignmentRepository:
    @staticmethod
    def lock_configuration(connection, actor):
        product_ids = [row[0] for row in connection.execute(
            'SELECT id FROM inventory_products WHERE business_id=%s ORDER BY id FOR SHARE',
            (actor.business_id,)).fetchall()]
        shelves = connection.execute('''SELECT id,name FROM inventory_shelves
            WHERE business_id=%s AND store_id=%s ORDER BY id FOR UPDATE''',
            (actor.business_id, actor.store_id)).fetchall()
        return product_ids, {str(row[0]): row[1] for row in shelves}

    @staticmethod
    def assign_line(connection, actor, count_id, line_id, shelf_id, shelf_name):
        connection.execute('''UPDATE inventory_count_lines
            SET shelf_id=%s,shelf_name=%s,version=version+1
            WHERE business_id=%s AND store_id=%s AND count_id=%s AND id=%s''',
            (shelf_id, shelf_name, actor.business_id, actor.store_id, count_id, line_id))
