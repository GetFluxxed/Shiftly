"""Count persistence uses the caller's authorized transaction only."""
import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP, localcontext
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from backend.shiftly.identity.contracts import IdentityError

from ..quantities import decimal_text
from ..packages import PackageRepository
from ..movements import MovementRepository
from ..validation import encode_product_cursor

PAGE_SIZE = 40
MAX_LINES = 10_000
MAX_RESET_PRODUCTS = 10_000


def rows(connection, query, parameters=()):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(query, parameters)
        return cursor.fetchall()


def decimal(value):
    return None if value is None else decimal_text(value)


def timestamp(value):
    return value.isoformat() if value is not None else None


def paged(records, render, *, id_key='product_id'):
    return {'items': [render(row) for row in records[:PAGE_SIZE]],
            'nextCursor': encode_product_cursor(records[PAGE_SIZE-1]['sort_name'], records[PAGE_SIZE-1][id_key]) if len(records)>PAGE_SIZE else None}


def product_snapshot(row):
    return {'productId': str(row['product_id']), 'name': row['name'], 'sku': row['sku'],
            'baseUnit': row['base_unit'], 'containerAmount': decimal(row['container_amount']),
            'weightPerEachKg':decimal(row.get('weight_per_each_kg')),
            'packages': row.get('packages', [])}


def quantity_kg(row, key='quantity', mass_key='quantity_kg'):
    quantity, mass, weight = row.get(key),row.get(mass_key),row.get('weight_per_each_kg')
    with localcontext() as context:
        context.prec = 50
        projected = ((quantity * weight).quantize(Decimal('0.000000001'),rounding=ROUND_HALF_UP)
                     if mass is None and quantity is not None and weight is not None else mass)
    return decimal(projected)


def observation(row):
    return {**product_snapshot(row), 'id': str(row['id']), 'shelfId': str(row['shelf_id']) if row['shelf_id'] else None,
            'shelfName': row['shelf_name'], 'quantity': decimal(row['quantity']), 'entry': row['entry'],
            'quantityKg':quantity_kg(row),
            'area': row['area'], 'version': row['version'], 'observedAt': timestamp(row['observed_at']), 'observedBy': row['observer_name']}


def comparison(row):
    quantity = row['quantity'] if row['missing'] == 0 else None
    previous = row['previous_quantity']
    with localcontext() as context:
        context.prec = 50
        difference_kg = (row['quantity_kg']-row['previous_quantity_kg']
                         if quantity is not None and row['quantity_kg'] is not None and row['previous_quantity_kg'] is not None else None)
    return {**product_snapshot(row), 'previousQuantity': decimal(previous), 'quantity': decimal(quantity),
            'backQuantity': decimal(row['back_quantity']) if row['workflow']=='back_front' and row['back_missing']==0 else None,
            'frontQuantity': decimal(row['front_quantity']) if row['workflow']=='back_front' and row['front_missing']==0 else None,
            'previousQuantityKg':quantity_kg(row,'previous_quantity','previous_quantity_kg'),
            'quantityKg':quantity_kg(row) if row['missing']==0 else None,
            'backQuantityKg':decimal(row['back_quantity_kg']) if row['workflow']=='back_front' and row['back_missing']==0 else None,
            'frontQuantityKg':decimal(row['front_quantity_kg']) if row['workflow']=='back_front' and row['front_missing']==0 else None,
            'differenceKg':decimal(difference_kg),
            'difference': decimal(quantity-previous) if quantity is not None and previous is not None else None,
            'locations': row['locations'], 'missing': row['missing']}


def stock_item(row):
    return {**product_snapshot(row), 'quantity': decimal(row['quantity']), 'active': row['active'],
            'quantityKg':quantity_kg(row),
            'countId': str(row['count_id']) if row['count_id'] else None,
            'countedOn': timestamp(row['counted_on']), 'updatedAt': timestamp(row['updated_at']),
            'lastCountedAt': timestamp(row['last_counted_at']), 'lastMovement': row['last_movement_kind'],
            'stockVersion': row['stock_version']}


class CountRepository:
    def reset_balances(self, connection, actor):
        balances = rows(connection, '''SELECT product_id,base_unit,quantity,version
            FROM inventory_stock_balances
            WHERE business_id=%s AND store_id=%s
            ORDER BY product_id LIMIT %s FOR UPDATE''',
            (actor.business_id,actor.store_id,MAX_RESET_PRODUCTS+1))
        if len(balances) > MAX_RESET_PRODUCTS:
            raise IdentityError('conflict','This store has more than 10,000 stock balances. Contact support before resetting stock.',reason='state_conflict')
        return balances

    def open_count_id(self, connection, actor):
        row = connection.execute("""SELECT id FROM inventory_counts
            WHERE business_id=%s AND store_id=%s AND state IN ('draft','review')
            ORDER BY started_at,id LIMIT 1""", (actor.business_id,actor.store_id)).fetchone()
        return str(row[0]) if row else None

    def scope(self, connection, actor, product_ids=None):
        return rows(connection, '''SELECT p.id AS product_id,p.name,p.sku,p.base_unit,p.container_amount,p.weight_per_each_kg,p.version AS product_version,
                   a.shelf_id,s.name AS shelf_name
            FROM inventory_products p
            LEFT JOIN inventory_shelf_products a ON a.business_id=p.business_id AND a.store_id=%s AND a.product_id=p.id AND a.active
            LEFT JOIN inventory_shelves s ON s.business_id=p.business_id AND s.store_id=%s AND s.id=a.shelf_id
            WHERE p.business_id=%s AND p.active AND (%s::uuid[] IS NULL OR p.id=ANY(%s::uuid[]))
            ORDER BY p.id,a.shelf_id LIMIT %s''', (actor.store_id,actor.store_id,actor.business_id,product_ids,product_ids,MAX_LINES+1))

    def lock_configuration(self, connection, actor):
        product_ids = [row[0] for row in connection.execute('''SELECT id FROM inventory_products WHERE business_id=%s
            ORDER BY id FOR SHARE''',(actor.business_id,)).fetchall()]
        connection.execute('''SELECT id FROM inventory_shelves WHERE business_id=%s AND store_id=%s
            ORDER BY id FOR SHARE''',(actor.business_id,actor.store_id)).fetchall()
        return product_ids

    def snapshot_scope(self, connection, actor, count_id):
        return rows(connection, '''SELECT p.product_id,p.name,p.sku,p.base_unit,p.container_amount,p.weight_per_each_kg,p.product_version,p.packages,
                   l.shelf_id,l.shelf_name,
                   EXISTS(SELECT 1 FROM inventory_count_lines observed
                     WHERE observed.count_id=p.count_id AND observed.product_id=p.product_id
                       AND observed.quantity IS NOT NULL) AS observed
            FROM inventory_count_products p JOIN inventory_count_lines l
              ON l.count_id=p.count_id AND l.product_id=p.product_id AND l.area IN ('single','back')
            WHERE p.business_id=%s AND p.store_id=%s AND p.count_id=%s
            ORDER BY p.product_id,l.shelf_id''',(actor.business_id,actor.store_id,count_id))

    @staticmethod
    def fingerprint(scope):
        frozen = [{key: str(value) if value is not None else None for key,value in row.items()
                   if key != 'weight_per_each_kg' or value is not None} for row in scope]
        return hashlib.sha256(json.dumps(frozen,sort_keys=True,separators=(',',':')).encode()).hexdigest()

    def count(self, connection, actor, count_id, *, lock=False):
        result = rows(connection, '''SELECT * FROM inventory_counts WHERE business_id=%s AND store_id=%s AND id=%s'''
                      + (' FOR UPDATE' if lock else ''), (actor.business_id,actor.store_id,count_id))
        return result[0] if result else None

    def summary(self, connection, actor, count_id):
        result = rows(connection, '''SELECT c.*,u.username AS starter, reviewer.username AS reviewer, poster.username AS poster,
            (SELECT count(*) FROM inventory_count_lines l WHERE l.count_id=c.id) AS total_lines,
            (SELECT count(*) FROM inventory_count_lines l WHERE l.count_id=c.id AND l.quantity IS NOT NULL) AS counted_lines,
            (SELECT count(*) FROM inventory_count_products p WHERE p.count_id=c.id) AS total_products,
            count(*) FILTER (WHERE l.area='back') AS back_total_lines,
            count(*) FILTER (WHERE l.area='back' AND l.quantity IS NOT NULL) AS back_counted_lines,
            count(*) FILTER (WHERE l.area='front') AS front_total_lines,
            count(*) FILTER (WHERE l.area='front' AND l.quantity IS NOT NULL) AS front_counted_lines,
            (SELECT count(*) FROM inventory_count_products p WHERE p.count_id=c.id
              AND NOT EXISTS (SELECT 1 FROM inventory_count_lines l
                WHERE l.count_id=p.count_id AND l.product_id=p.product_id AND l.quantity IS NULL)) AS counted_products
            FROM inventory_counts c JOIN account_users u ON u.id=c.started_by
            LEFT JOIN inventory_count_lines l ON l.count_id=c.id
            LEFT JOIN account_users reviewer ON reviewer.id=c.reviewed_by
            LEFT JOIN account_users poster ON poster.id=c.posted_by
            WHERE c.business_id=%s AND c.store_id=%s AND c.id=%s
            GROUP BY c.id,u.username,reviewer.username,poster.username''', (actor.business_id,actor.store_id,count_id))
        if not result:
            return None
        row = result[0]
        return {'id':str(row['id']), 'storeId':row['store_id'], 'businessDate':timestamp(row['business_date']),
                'state':row['state'], 'workflow':row['workflow'], 'version':row['version'], 'startedAt':timestamp(row['started_at']),
                'startedBy':row['starter'], 'reviewedAt':timestamp(row['reviewed_at']), 'reviewedBy':row['reviewer'],
                'postedAt':timestamp(row['posted_at']), 'postedBy':row['poster'],
                'totalLines':row['total_lines'], 'countedLines':row['counted_lines'], 'totalProducts':row['total_products'],
                'countedProducts':row['counted_products'],
                'backTotalLines':row['back_total_lines'] if row['workflow']=='back_front' else 0,
                'backCountedLines':row['back_counted_lines'] if row['workflow']=='back_front' else 0,
                'frontTotalLines':row['front_total_lines'] if row['workflow']=='back_front' else 0,
                'frontCountedLines':row['front_counted_lines'] if row['workflow']=='back_front' else 0}

    def dashboard(self, connection, actor):
        open_row = connection.execute("SELECT id FROM inventory_counts WHERE store_id=%s AND state IN ('draft','review')", (actor.store_id,)).fetchone()
        last_row = connection.execute("SELECT id FROM inventory_counts WHERE store_id=%s AND state='posted' ORDER BY posted_at DESC,id DESC LIMIT 1", (actor.store_id,)).fetchone()
        return {'storeId':actor.store_id,
                'openCount':self.summary(connection,actor,open_row[0]) if open_row else None,
                'lastCount':self.summary(connection,actor,last_row[0]) if last_row else None}

    def create(self, connection, actor, count_id, business_date, scope, workflow='single'):
        self.ensure_listings(connection,actor,{row['product_id'] for row in scope})
        connection.execute('''INSERT INTO inventory_counts(id,business_id,store_id,business_date,workflow,configuration_hash,started_by)
            VALUES(%s,%s,%s,%s,%s,%s,%s)''', (count_id,actor.business_id,actor.store_id,business_date,workflow,self.fingerprint(scope),actor.user_id))
        self.append_scope(connection,actor,count_id,scope,workflow)

    def ensure_listings(self, connection, actor, product_ids):
        if not product_ids:
            return
        connection.execute('''INSERT INTO inventory_store_products(business_id,store_id,product_id,active)
            SELECT p.business_id,%s,p.id,true FROM inventory_products p
            WHERE p.business_id=%s AND p.active AND p.id=ANY(%s::uuid[])
            ON CONFLICT (business_id,store_id,product_id) DO UPDATE SET active=true''',
            (actor.store_id,actor.business_id,list(product_ids)))

    def append_scope(self, connection, actor, count_id, scope, workflow):
        products = {row['product_id']:row for row in scope}
        for product in products.values():
            connection.execute('''INSERT INTO inventory_count_products(business_id,store_id,count_id,product_id,name,sku,base_unit,
                  container_amount,weight_per_each_kg,product_version,packages,previous_quantity,previous_count_id,previous_stock_version)
                SELECT %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,b.quantity,b.count_id,b.version
                FROM (SELECT 1) seed LEFT JOIN inventory_stock_balances b
                  ON b.business_id=%s AND b.store_id=%s AND b.product_id=%s''',
                (actor.business_id,actor.store_id,count_id,product['product_id'],product['name'],product['sku'],product['base_unit'],
                 product['container_amount'],product['weight_per_each_kg'],product['product_version'],
                 Jsonb(PackageRepository().packages(connection, actor.business_id, product['product_id'], active_only=True)),
                 actor.business_id,actor.store_id,product['product_id']))
        with connection.cursor() as cursor:
            back_area = 'back' if workflow == 'back_front' else 'single'
            values = [(str(uuid4()),actor.business_id,actor.store_id,count_id,row['product_id'],row['shelf_id'],row['shelf_name'] or 'Unassigned',back_area) for row in scope]
            if workflow == 'back_front':
                values += [(str(uuid4()),actor.business_id,actor.store_id,count_id,product_id,None,'Front','front') for product_id in products]
            cursor.executemany('''INSERT INTO inventory_count_lines(id,business_id,store_id,count_id,product_id,shelf_id,shelf_name,area)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s)''', values)

    def reconcile_products(self, connection, actor, count_id, updates):
        for update in updates:
            connection.execute('''UPDATE inventory_count_products
                SET name=%s,sku=%s,product_version=%s,container_amount=%s,weight_per_each_kg=%s,packages=%s
                WHERE business_id=%s AND store_id=%s AND count_id=%s AND product_id=%s''',
                (update['name'],update['sku'],update['product_version'],update['container_amount'],update['weight_per_each_kg'],Jsonb(update['packages']),
                 actor.business_id,actor.store_id,count_id,update['product_id']))

    def enable_two_pass(self, connection, actor, count_id):
        connection.execute("""UPDATE inventory_counts SET workflow='back_front',version=version+1,updated_at=NOW()
            WHERE id=%s""",(count_id,))
        connection.execute("""UPDATE inventory_count_lines SET area='back'
            WHERE business_id=%s AND store_id=%s AND count_id=%s AND area='single'""",
            (actor.business_id,actor.store_id,count_id))
        product_ids = self.product_ids(connection,actor,count_id)
        with connection.cursor() as cursor:
            cursor.executemany('''INSERT INTO inventory_count_lines
                (id,business_id,store_id,count_id,product_id,shelf_id,shelf_name,area)
                VALUES(%s,%s,%s,%s,%s,NULL,'Front','front')''',
                [(str(uuid4()),actor.business_id,actor.store_id,count_id,product_id) for product_id in product_ids])

    def product_ids(self, connection, actor, count_id):
        return {row['product_id'] for row in rows(connection, '''SELECT product_id FROM inventory_count_products
            WHERE business_id=%s AND store_id=%s AND count_id=%s ORDER BY product_id''',
            (actor.business_id,actor.store_id,count_id))}

    def line_count(self, connection, actor, count_id):
        return connection.execute('''SELECT count(*) FROM inventory_count_lines
            WHERE business_id=%s AND store_id=%s AND count_id=%s''',
            (actor.business_id,actor.store_id,count_id)).fetchone()[0]

    def area_counts(self, connection, actor, count_id):
        return {row['area']:row['amount'] for row in rows(connection, '''SELECT area,count(*) AS amount
            FROM inventory_count_lines WHERE business_id=%s AND store_id=%s AND count_id=%s GROUP BY area''',
            (actor.business_id,actor.store_id,count_id))}

    def update_configuration(self, connection, count_id, configuration_hash):
        connection.execute('''UPDATE inventory_counts SET configuration_hash=%s,version=version+1,updated_at=NOW()
            WHERE id=%s''', (configuration_hash,count_id))

    def line(self, connection, actor, count_id, line_id):
        result = rows(connection, '''SELECT l.*,p.name,p.sku,p.base_unit,p.container_amount,p.weight_per_each_kg,p.packages,u.username AS observer_name
            FROM inventory_count_lines l JOIN inventory_count_products p ON p.count_id=l.count_id AND p.product_id=l.product_id
            LEFT JOIN account_users u ON u.id=l.observed_by
            WHERE l.business_id=%s AND l.store_id=%s AND l.count_id=%s AND l.id=%s''', (actor.business_id,actor.store_id,count_id,line_id))
        return result[0] if result else None

    def save_line(self, connection, actor, count_id, line_id, quantity, quantity_kg_value, entry):
        connection.execute('''UPDATE inventory_count_lines SET quantity=%s,quantity_kg=%s,entry=%s,version=version+1,observed_by=%s,observed_at=NOW()
            WHERE count_id=%s AND id=%s AND store_id=%s''', (quantity,quantity_kg_value,Jsonb(entry),actor.user_id,count_id,line_id,actor.store_id))
        connection.execute('UPDATE inventory_counts SET version=version+1,updated_at=NOW() WHERE id=%s', (count_id,))

    def lines(self, connection, actor, count_id, query, after, shelf, missing):
        name, identifier = after or (None,None)
        result = rows(connection, '''SELECT l.*,p.name,p.sku,p.base_unit,p.container_amount,p.weight_per_each_kg,p.packages,u.username AS observer_name,
                   (inventory_key(p.name)||' / '||inventory_key(l.shelf_name)) COLLATE "C" AS sort_name
            FROM inventory_count_lines l JOIN inventory_count_products p ON p.count_id=l.count_id AND p.product_id=l.product_id
            LEFT JOIN account_users u ON u.id=l.observed_by
            WHERE l.business_id=%s AND l.store_id=%s AND l.count_id=%s
              AND (strpos(lower(p.name),lower(%s))>0 OR strpos(lower(p.sku),lower(%s))>0)
              AND (%s='' OR (%s='unassigned' AND l.shelf_id IS NULL AND l.area<>'front') OR l.shelf_id::text=%s)
              AND (NOT %s OR l.quantity IS NULL)
              AND (%s::text IS NULL OR ((inventory_key(p.name)||' / '||inventory_key(l.shelf_name)) COLLATE "C",l.id)>(%s::text COLLATE "C",%s::uuid))
            ORDER BY sort_name,l.id LIMIT %s''',
            (actor.business_id,actor.store_id,count_id,query,query,shelf,shelf,shelf,missing,name,name,identifier,PAGE_SIZE+1))
        return paged(result,observation,id_key='id')

    def comparisons(self, connection, actor, count_id, query='', after=None):
        name, identifier = after or (None,None)
        result = rows(connection, '''SELECT p.*,c.workflow,inventory_key(p.name) COLLATE "C" AS sort_name,
                   sum(l.quantity) AS quantity,sum(COALESCE(l.quantity_kg,round(l.quantity*p.weight_per_each_kg,9))) AS quantity_kg,
                   round(p.previous_quantity*p.weight_per_each_kg,9) AS previous_quantity_kg,count(*) AS locations,count(*) FILTER (WHERE l.quantity IS NULL) AS missing,
                   sum(l.quantity) FILTER (WHERE l.area IN ('single','back')) AS back_quantity,
                   sum(COALESCE(l.quantity_kg,round(l.quantity*p.weight_per_each_kg,9))) FILTER (WHERE l.area IN ('single','back')) AS back_quantity_kg,
                   count(*) FILTER (WHERE l.area IN ('single','back') AND l.quantity IS NULL) AS back_missing,
                   sum(l.quantity) FILTER (WHERE l.area='front') AS front_quantity,
                   sum(COALESCE(l.quantity_kg,round(l.quantity*p.weight_per_each_kg,9))) FILTER (WHERE l.area='front') AS front_quantity_kg,
                   count(*) FILTER (WHERE l.area='front' AND l.quantity IS NULL) AS front_missing
            FROM inventory_count_products p JOIN inventory_counts c ON c.id=p.count_id
            JOIN inventory_count_lines l ON l.count_id=p.count_id AND l.product_id=p.product_id
            WHERE p.business_id=%s AND p.store_id=%s AND p.count_id=%s
              AND (strpos(lower(p.name),lower(%s))>0 OR strpos(lower(p.sku),lower(%s))>0)
              AND (%s::text IS NULL OR (inventory_key(p.name) COLLATE "C",p.product_id)>(%s::text COLLATE "C",%s::uuid))
            GROUP BY p.count_id,p.product_id,c.workflow ORDER BY sort_name,p.product_id LIMIT %s''',
            (actor.business_id,actor.store_id,count_id,query,query,name,name,identifier,PAGE_SIZE+1))
        return paged(result,comparison)

    def totals(self, connection, actor, count_id):
        return rows(connection, '''SELECT p.product_id,p.base_unit,p.previous_quantity,p.previous_count_id,p.previous_stock_version,
                   sum(l.quantity) AS quantity,count(*) FILTER(WHERE l.quantity IS NULL) AS missing,
                   b.quantity AS current_quantity,b.count_id AS current_count_id,b.version AS current_stock_version
            FROM inventory_count_products p JOIN inventory_count_lines l ON l.count_id=p.count_id AND l.product_id=p.product_id
            LEFT JOIN inventory_stock_balances b ON b.store_id=p.store_id AND b.product_id=p.product_id
            WHERE p.business_id=%s AND p.store_id=%s AND p.count_id=%s
            GROUP BY p.count_id,p.product_id,b.quantity,b.count_id,b.version''', (actor.business_id,actor.store_id,count_id))

    def invalid_shape(self, connection, actor, count_id):
        return connection.execute('''SELECT EXISTS(
            SELECT 1 FROM inventory_count_products p JOIN inventory_counts c ON c.id=p.count_id
            LEFT JOIN inventory_count_lines l ON l.count_id=p.count_id AND l.product_id=p.product_id
            WHERE p.business_id=%s AND p.store_id=%s AND p.count_id=%s
            GROUP BY p.count_id,p.product_id,c.workflow
            HAVING (c.workflow='single' AND count(*) FILTER (WHERE l.area='single')<>count(l.id))
                OR (c.workflow='back_front' AND (count(*) FILTER (WHERE l.area='back')<1
                    OR count(*) FILTER (WHERE l.area='front')<>1
                    OR count(*) FILTER (WHERE l.area='single')<>0)))''',
            (actor.business_id,actor.store_id,count_id)).fetchone()[0]

    def transition(self, connection, actor, count_id, state):
        if state == 'review':
            connection.execute("UPDATE inventory_counts SET state='review',version=version+1,updated_at=NOW(),reviewed_by=%s,reviewed_at=NOW() WHERE id=%s", (actor.user_id,count_id))
        elif state == 'posted':
            connection.execute("UPDATE inventory_counts SET state='posted',version=version+1,updated_at=NOW(),posted_by=%s,posted_at=NOW() WHERE id=%s", (actor.user_id,count_id))
        else:
            connection.execute('UPDATE inventory_counts SET state=%s,version=version+1,updated_at=NOW() WHERE id=%s', (state,count_id))

    def post(self, connection, actor, count, totals):
        for row in totals:
            connection.execute('''INSERT INTO inventory_stock_postings(business_id,store_id,count_id,product_id,quantity_before,quantity_after,posted_by)
                VALUES(%s,%s,%s,%s,%s,%s,%s)''', (actor.business_id,actor.store_id,count['id'],row['product_id'],row['previous_quantity'],row['quantity'],actor.user_id))
            MovementRepository().apply(connection,actor,product_id=row['product_id'],base_unit=row['base_unit'],
                quantity_after=row['quantity'],kind='count',source_id=count['id'],count_id=count['id'],counted_on=count['business_date'])
        self.transition(connection,actor,count['id'],'posted')

    def history(self, connection, actor, after):
        result = rows(connection, '''SELECT id FROM inventory_counts WHERE business_id=%s AND store_id=%s AND state IN ('posted','cancelled')
            AND (%s::uuid IS NULL OR (started_at,id)<(SELECT started_at,id FROM inventory_counts WHERE id=%s AND store_id=%s))
            ORDER BY started_at DESC,id DESC LIMIT %s''', (actor.business_id,actor.store_id,after,after,actor.store_id,PAGE_SIZE+1))
        return {'items':[self.summary(connection,actor,row['id']) for row in result[:PAGE_SIZE]],
                'nextCursor':str(result[PAGE_SIZE-1]['id']) if len(result)>PAGE_SIZE else None}

    def stock(self, connection, actor, query='', after=None, shelf='', product_id=None):
        name, identifier = after or (None,None)
        result = rows(connection, '''SELECT p.id AS product_id,p.name,p.sku,COALESCE(b.base_unit,p.base_unit) AS base_unit,p.container_amount,p.weight_per_each_kg,
                   sp.active AND p.active AS active,b.quantity,b.count_id,b.counted_on,b.updated_at,p.name_sort AS sort_name,
                   b.last_counted_at,b.version AS stock_version,m.kind AS last_movement_kind
            FROM inventory_store_products sp JOIN inventory_products p ON p.business_id=sp.business_id AND p.id=sp.product_id
            LEFT JOIN inventory_stock_balances b ON b.business_id=sp.business_id AND b.store_id=sp.store_id AND b.product_id=sp.product_id
            LEFT JOIN inventory_stock_movements m ON m.id=b.last_movement_id
            WHERE sp.business_id=%s AND sp.store_id=%s AND ((sp.active AND p.active) OR b.product_id IS NOT NULL)
              AND (%s::uuid IS NULL OR p.id=%s)
              AND (strpos(lower(p.name),lower(%s))>0 OR strpos(lower(p.sku),lower(%s))>0)
              AND (%s='' OR EXISTS(SELECT 1 FROM inventory_shelf_products a WHERE a.store_id=sp.store_id AND a.product_id=p.id AND a.active AND a.shelf_id::text=%s)
                  OR (%s='unassigned' AND NOT EXISTS(SELECT 1 FROM inventory_shelf_products a WHERE a.store_id=sp.store_id AND a.product_id=p.id AND a.active)))
              AND (%s::text IS NULL OR (p.name_sort,p.id)>(%s::text COLLATE "C",%s::uuid))
            ORDER BY p.name_sort,p.id LIMIT %s''',
            (actor.business_id,actor.store_id,product_id,product_id,query,query,shelf,shelf,shelf,name,name,identifier,PAGE_SIZE+1))
        return paged(result,stock_item)

    def stock_locations(self, connection, actor, product_id, count_id, after):
        result = rows(connection, '''SELECT l.*,p.name,p.sku,p.base_unit,p.container_amount,p.weight_per_each_kg,p.packages,u.username AS observer_name
            FROM inventory_count_lines l JOIN inventory_count_products p ON p.count_id=l.count_id AND p.product_id=l.product_id
            LEFT JOIN account_users u ON u.id=l.observed_by
            WHERE l.business_id=%s AND l.store_id=%s AND l.product_id=%s AND l.count_id=%s AND (%s::uuid IS NULL OR l.id>%s)
            ORDER BY l.id LIMIT %s''', (actor.business_id,actor.store_id,product_id,count_id,after,after,PAGE_SIZE+1))
        return {'items':[observation(row) for row in result[:PAGE_SIZE]], 'nextCursor':str(result[PAGE_SIZE-1]['id']) if len(result)>PAGE_SIZE else None}
