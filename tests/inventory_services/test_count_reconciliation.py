from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest

from backend.shiftly.identity.contracts import IdentityError
from backend.shiftly.inventory.packages import PackageRepository


def fields(inventory, **values):
    return {'requestId':str(uuid4()),'expectedStoreId':inventory.stores[0],**values}


def denied(code, operation):
    with pytest.raises(IdentityError) as caught:
        operation()
    assert caught.value.code == code
    return caught.value


def product(inventory, *, name='Caramellatte', sku='CARAMEL', container=None, shelves=1):
    values = {'name':name,'sku':sku,'baseUnit':'kg'}
    if container is not None:
        values['containerAmount'] = container
    item = inventory.service.create_product(inventory.tokens['owner'],fields(inventory,**values))
    for index in range(shelves):
        shelf = inventory.service.create_shelf(inventory.tokens['owner'],fields(inventory,name=f'{name} shelf {index + 1}'))
        inventory.service.place(inventory.tokens['owner'],shelf['id'],item['id'],fields(
            inventory,version=shelf['version'],active=True))
    return item


def start(inventory):
    return inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-31',workflow='back_front'))


def lines_for(inventory, count, product_id):
    return [line for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
            if line['productId']==product_id]


def edit_container(inventory, item, amount, *, name=None, sku=None):
    return inventory.service.edit_product(inventory.tokens['owner'],item['id'],fields(
        inventory,name=name or item['name'],sku=sku or item['sku'],
        containerAmount=amount,version=item['version']))


def save_total(inventory, count, line, amount='2'):
    return inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry={'mode':'total','amount':amount,'unit':'kg'}))


def test_unobserved_product_refreshes_references_and_stales_old_lines(inventory):
    item = product(inventory,shelves=2)
    count = start(inventory)
    original = lines_for(inventory,count,item['id'])
    updated = edit_container(inventory,item,'1.5',name='Caramellatte mix',sku='CARAMEL-NEW')
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    assert detail['configurationChanged'] is True
    assert detail['catalogProductsAvailable'] is False
    assert detail['catalogRefreshAvailable'] is True

    result = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
        inventory,version=detail['version']))
    assert result['refreshedProducts']==1 and result['addedProducts']==0 and result['addedLines']==0
    assert result['configurationChanged'] is False
    assert result['catalogRefreshAvailable'] is False
    refreshed = lines_for(inventory,result,item['id'])
    assert {line['id'] for line in refreshed} == {line['id'] for line in original}
    assert all(line['name']=='Caramellatte mix' and line['sku']=='CARAMEL-NEW' for line in refreshed)
    assert all(line['containerAmount']=='1.5' and line['version']==2 for line in refreshed)
    assert all(line['packages'][0]['amount']=='1.5' for line in refreshed)
    denied('conflict',lambda: save_total(inventory,result,original[0]))
    saved = save_total(inventory,result,refreshed[0])
    assert saved['line']['quantity']=='2'
    with inventory.connect() as connection:
        row = connection.execute('''SELECT product_version,container_amount FROM inventory_count_products
            WHERE count_id=%s AND product_id=%s''',(count['id'],item['id'])).fetchone()
    assert row == (updated['version'],pytest.approx(1.5))


def test_any_observation_freezes_all_product_references_while_metadata_refreshes(inventory):
    item = product(inventory,container='1',shelves=2)
    count = start(inventory)
    original = lines_for(inventory,count,item['id'])
    back = next(line for line in original if line['area']=='back')
    observed = inventory.counts.save(inventory.tokens['owner'],count['id'],back['id'],fields(
        inventory,version=back['version'],entry={
            'mode':'containers','fullContainers':1,'partialAmount':'0','partialUnit':'kg'}))
    updated = edit_container(inventory,item,'1.5',name='Renamed caramel')
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    reconciled = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
        inventory,version=detail['version']))
    refreshed = lines_for(inventory,reconciled,item['id'])
    assert all(line['name']=='Renamed caramel' and line['containerAmount']=='1' for line in refreshed)
    assert all(line['packages'][0]['amount']=='1' for line in refreshed)
    versions = {line['id']:line['version'] for line in refreshed}
    assert versions[back['id']]==observed['line']['version']
    assert all(versions[line['id']]==line['version'] for line in original if line['id']!=back['id'])
    assert next(line for line in refreshed if line['id']==back['id'])['quantity']=='1'
    with inventory.connect() as connection:
        snapshot = connection.execute('''SELECT product_version,container_amount FROM inventory_count_products
            WHERE count_id=%s AND product_id=%s''',(count['id'],item['id'])).fetchone()
    assert snapshot == (updated['version'],pytest.approx(1))


def test_addition_and_reference_refresh_are_one_idempotent_reconciliation(inventory):
    original = product(inventory)
    count = start(inventory)
    edit_container(inventory,original,'1.5')
    added = product(inventory,name='New product',sku='NEW-PRODUCT')
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    assert detail['catalogProductsAvailable'] is True and detail['catalogRefreshAvailable'] is True
    body = fields(inventory,version=detail['version'])
    result = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],body)
    assert result['addedProducts']==1 and result['addedLines']==2 and result['refreshedProducts']==1
    assert inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],body)==result
    added_lines = lines_for(inventory,result,added['id'])
    assert sorted(line['area'] for line in added_lines)==['back','front']
    assert result['version']==count['version']+1


def test_single_addition_does_not_reload_packages_for_unchanged_snapshot(inventory, monkeypatch):
    product(inventory,name='Existing one',sku='EXISTING-1')
    product(inventory,name='Existing two',sku='EXISTING-2')
    count = start(inventory)
    added = product(inventory,name='Added only',sku='ADDED-ONLY')
    calls = []
    original = PackageRepository.packages
    with monkeypatch.context() as patch:
        patch.setattr(PackageRepository,'packages',lambda self,connection,business_id,product_id,active_only=False:
            (calls.append(str(product_id)) or original(self,connection,business_id,product_id,active_only)))
        result = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
            inventory,version=count['version']))
    assert result['addedProducts']==1 and result['refreshedProducts']==0
    assert calls==[added['id']]


def test_new_shelf_after_scope_snapshot_is_not_silently_acknowledged(inventory, monkeypatch):
    item = product(inventory)
    count = start(inventory)
    edit_container(inventory,item,'1.5')
    repository = inventory.counts.repository
    inserted = False
    original = repository.scope
    def frozen_scope(*args, **kwargs):
        nonlocal inserted
        rows = original(*args, **kwargs)
        if not inserted:
            inserted = True
            shelf_id = str(uuid4())
            with inventory.connect() as independent:
                independent.execute('''INSERT INTO inventory_shelves(id,business_id,store_id,name)
                    VALUES(%s,%s,%s,%s)''',(shelf_id,inventory.companies[0],inventory.stores[0],
                                           'Shelf created during reconciliation'))
                independent.execute('''INSERT INTO inventory_shelf_products
                    (business_id,store_id,shelf_id,product_id,active) VALUES(%s,%s,%s,%s,true)''',
                    (inventory.companies[0],inventory.stores[0],shelf_id,item['id']))
        return rows
    with monkeypatch.context() as patch:
        patch.setattr(repository,'scope',frozen_scope)
        reconciled = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
            inventory,version=count['version']))
    assert reconciled['configurationChanged'] is False
    changed = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    assert changed['configurationChanged'] is True
    for line in inventory.counts.lines(inventory.tokens['owner'],count['id'],missing=True)['items']:
        reconciled = save_total(inventory,reconciled,line,'0')['count']
    denied('conflict',lambda: inventory.counts.transition(
        inventory.tokens['owner'],count['id'],'review',fields(inventory,version=reconciled['version'])))


def test_incompatible_shelf_rename_stays_blocked_but_draft_can_cancel(inventory):
    item = product(inventory)
    count = start(inventory)
    with inventory.connect() as connection:
        shelf_id = connection.execute('SELECT shelf_id FROM inventory_count_lines WHERE count_id=%s AND product_id=%s AND area=%s',
                                      (count['id'],item['id'],'back')).fetchone()[0]
    shelf = inventory.service.shelf(inventory.tokens['owner'],str(shelf_id))
    inventory.service.edit_shelf(inventory.tokens['owner'],str(shelf_id),fields(
        inventory,version=shelf['version'],name='Renamed shelf'))
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    assert detail['configurationChanged'] is True
    assert detail['catalogProductsAvailable'] is False and detail['catalogRefreshAvailable'] is False
    denied('conflict',lambda: inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
        inventory,version=detail['version'])))
    cancelled = inventory.counts.transition(inventory.tokens['owner'],count['id'],'cancel',fields(
        inventory,version=detail['version']))
    assert cancelled['state']=='cancelled'


def test_refresh_and_old_offline_save_serialize_without_reinterpretation(inventory):
    item = product(inventory)
    count = start(inventory)
    old_line = lines_for(inventory,count,item['id'])[0]
    edit_container(inventory,item,'1.5')
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])

    def refresh():
        try:
            return inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
                inventory,version=detail['version']))
        except IdentityError as error:
            return error.code
    def queued_save():
        try:
            return save_total(inventory,count,old_line)
        except IdentityError as error:
            return error.code
    with ThreadPoolExecutor(2) as pool:
        refresh_future, save_future = pool.submit(refresh), pool.submit(queued_save)
        refresh_result, save_result = refresh_future.result(), save_future.result()

    if isinstance(refresh_result,dict):
        assert save_result=='conflict'
        current = lines_for(inventory,refresh_result,item['id'])[0]
        assert current['containerAmount']=='1.5' and current['quantity'] is None
    else:
        assert refresh_result=='conflict' and isinstance(save_result,dict)
        current_count = inventory.counts.detail(inventory.tokens['owner'],count['id'])
        reconciled = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
            inventory,version=current_count['version']))
        current = lines_for(inventory,reconciled,item['id'])[0]
        assert current['containerAmount'] is None and current['quantity']=='2'


def test_database_guard_rejects_observed_reference_rewrite_and_closed_history(inventory):
    item = product(inventory,container='1')
    count = start(inventory)
    line = lines_for(inventory,count,item['id'])[0]
    saved = save_total(inventory,count,line)['count']
    with pytest.raises(psycopg.errors.CheckViolation),inventory.connect() as connection:
        connection.execute('''UPDATE inventory_count_products SET container_amount=2,product_version=product_version+1
            WHERE count_id=%s AND product_id=%s''',(count['id'],item['id']))
    count = saved
    for remaining in inventory.counts.lines(inventory.tokens['owner'],count['id'],missing=True)['items']:
        count = save_total(inventory,count,remaining,'0')['count']
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(
        inventory,version=count['version']))
    posted = inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',fields(
        inventory,version=reviewed['version']))
    with pytest.raises(psycopg.errors.CheckViolation),inventory.connect() as connection:
        connection.execute("UPDATE inventory_count_products SET name='rewritten',product_version=product_version+1 WHERE count_id=%s",(posted['id'],))
