from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest

from tests.inventory_services.test_counts import back_line, complete_front_zero
from backend.shiftly.identity.contracts import IdentityError
from backend.shiftly.inventory.movements import MovementRepository
from backend.shiftly.production.service import ProductionService
from backend.shiftly.runtime.migrate import MIGRATIONS, migrate


def fields(inventory, **values):
    return {'requestId':str(uuid4()), 'expectedStoreId':inventory.stores[0], **values}


def denied(code, operation):
    with pytest.raises(IdentityError) as caught:
        operation()
    assert caught.value.code == code
    return caught.value


def stocked_product(inventory, *, amount='13250.000001', unit='g', name='Reset product', sku='RESET-1'):
    product = inventory.service.create_product(
        inventory.tokens['owner'], fields(inventory,name=name,sku=sku,baseUnit='kg'))
    shelf = inventory.service.create_shelf(
        inventory.tokens['owner'], fields(inventory,name='Reset shelf '+sku))
    inventory.service.place(inventory.tokens['owner'],shelf['id'],product['id'],
                            fields(inventory,version=shelf['version'],active=True))
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-29'))
    existing = {item['productId']:item['quantity'] for item in inventory.counts.stock(inventory.tokens['owner'])['items']}
    for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']:
        if line['area'] == 'front':
            line_amount,line_unit = '0',line['baseUnit']
        elif line['productId'] == product['id']:
            line_amount,line_unit = amount,unit
        elif line['baseUnit'] == 'kg':
            line_amount,line_unit = format((Decimal(existing[line['productId']])*1000).normalize(),'f'),'g'
        else:
            line_amount,line_unit = existing[line['productId']],line['baseUnit']
        saved = inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],
            fields(inventory,version=line['version'],entry={'mode':'total','amount':line_amount,'unit':line_unit}))
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',
                                            fields(inventory,version=saved['count']['version']))
    inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',
                                fields(inventory,version=reviewed['version']))
    return product, shelf


def reset_body(inventory, preview, **values):
    return fields(inventory,stockFingerprint=preview['stockFingerprint'],confirmed=True,**values)


def test_reset_preserves_catalog_count_metadata_and_history(inventory):
    product, shelf = stocked_product(inventory)
    zero, _ = stocked_product(inventory,amount='0',name='Already zero',sku='RESET-0')
    unknown = inventory.service.create_product(
        inventory.tokens['owner'],fields(inventory,name='No balance',sku='RESET-NONE',baseUnit='each'))
    inventory.service.product_state(inventory.tokens['owner'],product['id'],
                                    fields(inventory,version=product['version'],active=False))
    with inventory.connect() as connection:
        before = connection.execute('''SELECT count_id,counted_on,last_counted_at,version
            FROM inventory_stock_balances WHERE store_id=%s AND product_id=%s''',
            (inventory.stores[0],product['id'])).fetchone()
        preserved = {table:connection.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in (
            'inventory_products','inventory_packages','inventory_shelves','inventory_counts','inventory_stock_postings')}
        movements_before = connection.execute('SELECT count(*) FROM inventory_stock_movements').fetchone()[0]

    preview = inventory.counts.reset_preview(inventory.tokens['owner'])
    assert preview['productCount'] == 2
    assert preview['nonzeroProducts'] == 1
    assert preview['openCountId'] is None
    result = inventory.counts.reset_stock(inventory.tokens['owner'],reset_body(inventory,preview))
    assert result['resetProducts'] == 2 and result['changedProducts'] == 1

    with inventory.connect() as connection:
        balances = connection.execute('''SELECT product_id,quantity,count_id,counted_on,last_counted_at,version
            FROM inventory_stock_balances WHERE store_id=%s ORDER BY product_id''',(inventory.stores[0],)).fetchall()
        assert {str(row[0]):row[1] for row in balances} == {product['id']:Decimal(0),zero['id']:Decimal(0)}
        current = next(row for row in balances if str(row[0]) == product['id'])
        assert current[2:5] == before[:3] and current[5] == before[3]+1
        assert connection.execute("SELECT count(*) FROM inventory_stock_movements WHERE kind='reset'").fetchone()[0] == 2
        assert connection.execute('SELECT count(*) FROM inventory_stock_movements').fetchone()[0] == movements_before+2
        assert {table:connection.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in preserved} == preserved
        assert connection.execute('SELECT count(*) FROM inventory_stock_balances WHERE product_id=%s',(unknown['id'],)).fetchone()[0] == 0
        assert connection.execute('SELECT active FROM inventory_products WHERE id=%s',(product['id'],)).fetchone()[0] is False
        assert connection.execute('SELECT count(*) FROM inventory_shelf_products WHERE shelf_id=%s',(shelf['id'],)).fetchone()[0] == 1


def test_reset_owner_only_selected_store_idempotency_and_api(inventory):
    product, _ = stocked_product(inventory)
    second_fields = lambda **values: {'requestId':str(uuid4()),'expectedStoreId':inventory.stores[1],**values}
    second_shelf = inventory.service.create_shelf(inventory.second,second_fields(name='Other store shelf'))
    inventory.service.place(inventory.second,second_shelf['id'],product['id'],
                            second_fields(version=second_shelf['version'],active=True))
    second_count = inventory.counts.start(inventory.second,second_fields(businessDate='2026-10-29'))
    second_line = back_line(inventory,second_count['id'],token=inventory.second)
    second_saved = inventory.counts.save(inventory.second,second_count['id'],second_line['id'],
        second_fields(version=second_line['version'],entry={'mode':'total','amount':'7','unit':'kg'}))
    second_saved['count'] = complete_front_zero(inventory,second_saved['count'],token=inventory.second,store=inventory.stores[1])
    second_reviewed = inventory.counts.transition(inventory.second,second_count['id'],'review',
        second_fields(version=second_saved['count']['version']))
    inventory.counts.transition(inventory.second,second_count['id'],'post',
                                second_fields(version=second_reviewed['version']))
    preview = inventory.counts.reset_preview(inventory.tokens['owner'])
    owner_caps = sorted(inventory.accounts.resolve_actor(inventory.tokens['owner']).capabilities)
    with inventory.connect() as connection:
        connection.execute('UPDATE account_store_memberships SET capabilities=%s WHERE user_id=%s',
                           (owner_caps,inventory.users['delegate']))
        connection.execute('UPDATE business_memberships SET capabilities=%s WHERE user_id=%s',
                           (owner_caps,inventory.users['delegate']))
    for name in ('manager','crew','delegate'):
        denied('forbidden',lambda name=name:inventory.counts.reset_preview(inventory.tokens[name]))
        denied('forbidden',lambda name=name:inventory.counts.reset_stock(inventory.tokens[name],reset_body(inventory,preview)))
    denied('conflict',lambda:inventory.counts.reset_stock(inventory.tokens['owner'],
        {**reset_body(inventory,preview),'expectedStoreId':inventory.stores[1]}))
    body = reset_body(inventory,preview)
    result = inventory.counts.reset_stock(inventory.tokens['owner'],body)
    assert inventory.counts.reset_stock(inventory.tokens['owner'],body) == result
    denied('conflict',lambda:inventory.counts.reset_stock(inventory.tokens['owner'],
        {**body,'stockFingerprint':'0'*64}))

    headers = {'Authorization':'Bearer '+inventory.tokens['owner']}
    api_preview = inventory.client.get('/api/mobile/inventory/stock/reset-preview',headers=headers)
    assert api_preview.status_code == 200 and api_preview.json()['productCount'] == 1
    api_body = reset_body(inventory,api_preview.json())
    response = inventory.client.post('/api/mobile/inventory/stock/reset',headers=headers,json=api_body)
    assert response.status_code == 200 and response.json()['resetProducts'] == 1
    assert inventory.counts.stock(inventory.second)['items'][0]['quantity'] == '7'

    with inventory.connect() as connection:
        connection.execute("UPDATE business_memberships SET role='admin' WHERE user_id=%s",
                           (inventory.users['owner'],))
        connection.execute("UPDATE account_store_memberships SET role='admin' WHERE user_id=%s",
                           (inventory.users['owner'],))
    denied('forbidden',lambda:inventory.counts.reset_stock(inventory.tokens['owner'],body))


def test_reset_rejects_invalid_stale_and_open_count_and_rolls_back(inventory, monkeypatch):
    stocked_product(inventory)
    preview = inventory.counts.reset_preview(inventory.tokens['owner'])
    denied('invalid',lambda:inventory.counts.reset_stock(inventory.tokens['owner'],
        fields(inventory,stockFingerprint=preview['stockFingerprint'],confirmed=False)))
    with inventory.connect() as connection:
        connection.execute('UPDATE inventory_stock_balances SET version=version+1 WHERE store_id=%s',(inventory.stores[0],))
    denied('conflict',lambda:inventory.counts.reset_stock(inventory.tokens['owner'],reset_body(inventory,preview)))

    current = inventory.counts.reset_preview(inventory.tokens['owner'])
    open_count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-30'))
    denied('conflict',lambda:inventory.counts.reset_stock(inventory.tokens['owner'],reset_body(inventory,current)))
    inventory.counts.transition(inventory.tokens['owner'],open_count['id'],'cancel',
                                fields(inventory,version=open_count['version']))
    current = inventory.counts.reset_preview(inventory.tokens['owner'])
    with monkeypatch.context() as patch:
        patch.setattr(inventory.counts.audit,'record',lambda *_: (_ for _ in ()).throw(RuntimeError('audit failed')))
        with pytest.raises(RuntimeError):
            inventory.counts.reset_stock(inventory.tokens['owner'],reset_body(inventory,current))
    assert inventory.counts.stock(inventory.tokens['owner'])['items'][0]['quantity'] == '13.250000001'
    with inventory.connect() as connection:
        assert connection.execute("SELECT count(*) FROM inventory_stock_movements WHERE kind='reset'").fetchone()[0] == 0


def test_concurrent_reset_serializes_duplicate_and_stale_requests(inventory):
    stocked_product(inventory)
    preview = inventory.counts.reset_preview(inventory.tokens['owner'])
    duplicate = reset_body(inventory,preview)
    with ThreadPoolExecutor(2) as pool:
        same = list(pool.map(lambda _:inventory.counts.reset_stock(inventory.tokens['owner'],duplicate),range(2)))
    assert same[0] == same[1]
    fresh = inventory.counts.reset_preview(inventory.tokens['owner'])
    bodies = [reset_body(inventory,fresh),reset_body(inventory,fresh)]
    outcomes = []
    def attempt(body):
        try:
            return inventory.counts.reset_stock(inventory.tokens['owner'],body)
        except IdentityError as error:
            return error.code
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(attempt,bodies))
    assert sum(isinstance(value,dict) for value in outcomes) == 1
    assert outcomes.count('conflict') == 1


def test_reset_blocks_old_production_reversal_but_allows_post_reset_reversal(inventory):
    product, _ = stocked_product(inventory,amount='20',unit='kg')
    production = ProductionService(inventory.connect,inventory.accounts)
    recipe = production.create_recipe(inventory.tokens['owner'],fields(inventory,name='Reset recipe',
        yieldAmount='1',yieldUnit='batch',instructions='',ingredients=[{'productId':product['id'],'amount':'2','unit':'kg'}]))
    def submit():
        return production.confirm(inventory.tokens['owner'],fields(inventory,logId=str(uuid4()),confirmed=True,
            businessDate='2026-10-29',entries=[{'recipeId':recipe['id'],'revisionId':recipe['revisionId'],'batches':1}]))
    old = submit()
    preview = inventory.counts.reset_preview(inventory.tokens['owner'])
    inventory.counts.reset_stock(inventory.tokens['owner'],reset_body(inventory,preview))
    denied('conflict',lambda:production.reverse(inventory.tokens['owner'],old['id'],fields(inventory,reason='Too late')))

    # Establish stock after the barrier, then a later production entry remains reversible.
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-30'))
    line = back_line(inventory,count['id'])
    saved = inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],
        fields(inventory,version=line['version'],entry={'mode':'total','amount':'10','unit':'kg'}))
    saved['count'] = complete_front_zero(inventory,saved['count'])
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(inventory,version=saved['count']['version']))
    inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',fields(inventory,version=reviewed['version']))
    later = submit()
    assert production.reverse(inventory.tokens['owner'],later['id'],fields(inventory,reason='Valid correction'))['state'] == 'reversed'


def test_reset_movement_requires_zero_in_service(inventory):
    product, _ = stocked_product(inventory)
    with inventory.connect() as connection:
        actor = inventory.accounts.require_selected_store(
            inventory.tokens['owner'],'inventory.view',connection=connection,expected_store_id=inventory.stores[0])
        MovementRepository.lock_store(connection,actor)
        with pytest.raises(ValueError,match='zero'):
            MovementRepository().apply(connection,actor,product_id=product['id'],base_unit='kg',
                quantity_after=Decimal('1'),kind='reset',source_id=str(uuid4()))


def test_upgrade_030_preserves_029_history_and_guards_reset_ledger(empty_database, tmp_path):
    before_030 = tmp_path/'before-030'
    before_030.mkdir()
    for path in MIGRATIONS.glob('*.sql'):
        if path.name < '030_':
            (before_030/path.name).symlink_to(path.resolve())
    connect = lambda: psycopg.connect(empty_database)
    migrate(connect,directory=before_030)
    product_id,count_id,movement_id = (str(uuid4()) for _ in range(3))
    with connect() as connection:
        business = connection.execute("INSERT INTO businesses(name) VALUES('030 upgrade') RETURNING id").fetchone()[0]
        store = connection.execute("""INSERT INTO stores(name,access_code_hash,business_id)
            VALUES('Upgrade store',repeat('a',64),%s) RETURNING id""",(business,)).fetchone()[0]
        user = connection.execute("""INSERT INTO account_users(username,display_name,password_salt,password_hash)
            VALUES('upgrade-030','Owner','salt','hash') RETURNING id""").fetchone()[0]
        connection.execute("""INSERT INTO inventory_products(id,business_id,sku,name,base_unit)
            VALUES(%s,%s,'UP-030','Existing product','kg')""",(product_id,business))
        connection.execute("INSERT INTO inventory_product_skus(business_id,product_id,sku) VALUES(%s,%s,'UP-030')",
                           (business,product_id))
        connection.execute("INSERT INTO inventory_store_products(business_id,store_id,product_id) VALUES(%s,%s,%s)",
                           (business,store,product_id))
        connection.execute("""INSERT INTO inventory_counts
            (id,business_id,store_id,business_date,configuration_hash,started_by)
            VALUES(%s,%s,%s,'2026-10-29',%s,%s)""",
            (count_id,business,store,'a'*64,user))
        connection.execute("""INSERT INTO inventory_count_products
            (business_id,store_id,count_id,product_id,name,sku,base_unit,product_version)
            VALUES(%s,%s,%s,%s,'Existing product','UP-030','kg',1)""",
            (business,store,count_id,product_id))
        connection.execute("UPDATE inventory_counts SET state='review',version=2 WHERE id=%s",(count_id,))
        connection.execute("""INSERT INTO inventory_stock_postings
            (business_id,store_id,count_id,product_id,quantity_before,quantity_after,posted_by)
            VALUES(%s,%s,%s,%s,NULL,5,%s)""",(business,store,count_id,product_id,user))
        connection.execute("""UPDATE inventory_counts
            SET state='posted',version=3,posted_by=%s,posted_at=NOW() WHERE id=%s""",(user,count_id))
        connection.execute("""INSERT INTO inventory_stock_movements
            (id,business_id,store_id,product_id,base_unit,kind,source_id,quantity_before,quantity_after,version,actor_user_id)
            VALUES(%s,%s,%s,%s,'kg','opening',%s,NULL,5,1,%s)""",
            (movement_id,business,store,product_id,count_id,user))
        connection.execute("""INSERT INTO inventory_stock_balances
            (business_id,store_id,product_id,count_id,quantity,base_unit,counted_on,version,last_movement_id,last_counted_at)
            VALUES(%s,%s,%s,%s,5,'kg','2026-10-29',1,%s,NOW())""",
            (business,store,product_id,count_id,movement_id))
        history = connection.execute('SELECT * FROM inventory_stock_movements').fetchall()
        balance = connection.execute('SELECT * FROM inventory_stock_balances').fetchall()
        count_metadata = connection.execute('SELECT * FROM inventory_counts').fetchall()

    assert migrate(connect) == [path.name for path in sorted(MIGRATIONS.glob('*.sql')) if path.name >= '030_']
    with connect() as connection:
        assert connection.execute('SELECT * FROM inventory_stock_movements').fetchall() == history
        assert connection.execute('SELECT * FROM inventory_stock_balances').fetchall() == balance
        upgraded_counts = connection.execute('SELECT * FROM inventory_counts').fetchall()
        assert [row[:len(count_metadata[0])] for row in upgraded_counts] == count_metadata
        assert all(row[-1] == 'single' for row in upgraded_counts)
        reset_id,reset_movement = str(uuid4()),str(uuid4())
        connection.execute("""INSERT INTO inventory_stock_movements
            (id,business_id,store_id,product_id,base_unit,kind,source_id,quantity_before,quantity_after,version,actor_user_id)
            VALUES(%s,%s,%s,%s,'kg','reset',%s,5,0,2,%s)""",
            (reset_movement,business,store,product_id,reset_id,user))
    with pytest.raises(psycopg.errors.CheckViolation),connect() as connection:
        connection.execute("""INSERT INTO inventory_stock_movements
            (business_id,store_id,product_id,base_unit,kind,source_id,quantity_before,quantity_after,version,actor_user_id)
            VALUES(%s,%s,%s,'kg','reset',%s,0,1,3,%s)""",
            (business,store,product_id,str(uuid4()),user))
    for target in (movement_id,reset_movement):
        with pytest.raises(psycopg.errors.CheckViolation),connect() as connection:
            connection.execute('DELETE FROM inventory_stock_movements WHERE id=%s',(target,))
