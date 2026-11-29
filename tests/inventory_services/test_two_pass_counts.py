from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg

import pytest

from backend.shiftly.identity.contracts import IdentityError


def fields(inventory, **values):
    return {'requestId':str(uuid4()),'expectedStoreId':inventory.stores[0],**values}


def product_with_shelves(inventory, shelves=1):
    product = inventory.service.create_product(inventory.tokens['owner'], fields(
        inventory,name='Two Pass Product',sku='TWO-PASS',baseUnit='kg',containerAmount='6'))
    for index in range(shelves):
        shelf = inventory.service.create_shelf(inventory.tokens['owner'], fields(
            inventory,name=f'Back {index + 1}'))
        inventory.service.place(inventory.tokens['owner'],shelf['id'],product['id'],fields(
            inventory,version=shelf['version'],active=True))
    return product


def save(inventory, count_id, line, amount):
    return inventory.counts.save(inventory.tokens['owner'],count_id,line['id'],fields(
        inventory,version=line['version'],entry={'mode':'total','amount':amount,'unit':'kg'}))


def denied(code, operation):
    with pytest.raises(IdentityError) as caught:
        operation()
    assert caught.value.code == code


def legacy_count(inventory):
    repository = inventory.counts.repository
    count_id = str(uuid4())
    with inventory.connect() as connection:
        actor = inventory.accounts.require_selected_store(
            inventory.tokens['owner'],'counts.submit',connection=connection,
            expected_store_id=inventory.stores[0])
        scope = repository.scope(connection,actor)
        repository.ensure_listings(connection,actor,{row['product_id'] for row in scope})
        connection.execute('''INSERT INTO inventory_counts
            (id,business_id,store_id,business_date,workflow,configuration_hash,started_by)
            VALUES(%s,%s,%s,'2026-10-31','single',%s,%s)''',
            (count_id,actor.business_id,actor.store_id,repository.fingerprint(scope),actor.user_id))
        repository.append_scope(connection,actor,count_id,scope,'single')
    return inventory.counts.detail(inventory.tokens['owner'],count_id)


def test_explicit_two_pass_count_sums_components_independently(inventory):
    product_with_shelves(inventory,shelves=2)
    count = inventory.counts.start(inventory.tokens['owner'],fields(
        inventory,businessDate='2026-10-31',workflow='back_front'))
    assert count['workflow']=='back_front'
    assert (count['backTotalLines'],count['frontTotalLines'],count['totalLines']) == (2,1,3)
    lines = inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
    backs = [line for line in lines if line['area']=='back']
    front = [line for line in lines if line['area']=='front']
    assert len(backs)==2 and len(front)==1
    assert front[0]['shelfId'] is None and front[0]['shelfName']=='Front'

    first = save(inventory,count['id'],backs[0],'2')['count']
    second = save(inventory,count['id'],backs[1],'3')['count']
    partial = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert partial['backQuantity']=='5' and partial['frontQuantity'] is None
    assert partial['quantity'] is None and partial['difference'] is None
    assert second['countedProducts']==0
    denied('conflict',lambda: inventory.counts.transition(
        inventory.tokens['owner'],count['id'],'review',fields(inventory,version=second['version'])))

    front_result = save(inventory,count['id'],front[0],'1.25')
    exact = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert exact['backQuantity']=='5' and exact['frontQuantity']=='1.25' and exact['quantity']=='6.25'
    completed = save(inventory,count['id'],front_result['line'],'0')['count']
    zero = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert zero['backQuantity']=='5' and zero['frontQuantity']=='0' and zero['quantity']=='5'
    assert completed['countedProducts']==1 and completed['frontCountedLines']==1
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(
        inventory,version=completed['version']))
    posted = inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',fields(
        inventory,version=reviewed['version']))
    assert posted['state']=='posted'


def test_legacy_draft_adoption_preserves_back_evidence_and_replays(inventory):
    product_with_shelves(inventory,shelves=2)
    count = legacy_count(inventory)
    original_lines = inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
    line, queued_line = original_lines
    entry = {'mode':'containers','fullContainers':1,'partialAmount':'500','partialUnit':'g'}
    saved = inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry=entry))
    with inventory.connect() as connection:
        before = connection.execute('''SELECT id,version,quantity,entry,observed_by,observed_at
            FROM inventory_count_lines WHERE id=%s''',(line['id'],)).fetchone()

    body = fields(inventory,version=saved['count']['version'],existingAmounts='back_stock_only')
    adopted = inventory.counts.enable_two_pass(inventory.tokens['owner'],count['id'],body)
    assert inventory.counts.enable_two_pass(inventory.tokens['owner'],count['id'],body)==adopted
    assert adopted['workflow']=='back_front' and adopted['countedProducts']==0
    lines = inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
    back = next(item for item in lines if item['area']=='back')
    front = next(item for item in lines if item['area']=='front')
    assert back['id']==line['id'] and back['version']==before[1]
    assert back['quantity']=='6.5' and back['entry']==entry and back['observedAt'] is not None
    assert front['quantity'] is None and front['version']==1
    with inventory.connect() as connection:
        after = connection.execute('''SELECT id,version,quantity,entry,observed_by,observed_at
            FROM inventory_count_lines WHERE id=%s''',(line['id'],)).fetchone()
    assert after==before
    queued = inventory.counts.save(inventory.tokens['owner'],count['id'],queued_line['id'],fields(
        inventory,version=queued_line['version'],entry={'mode':'total','amount':'2','unit':'kg'}))
    assert queued['line']['area']=='back' and queued['line']['quantity']=='2'

    endpoint = inventory.client.post(
        f"/api/mobile/inventory/counts/{count['id']}/enable-two-pass",
        headers={'Authorization':'Bearer '+inventory.tokens['owner']},
        json=fields(inventory,version=adopted['version'],existingAmounts='front_and_back'))
    assert endpoint.status_code==400

    changed = dict(body,version=adopted['version'])
    denied('conflict',lambda: inventory.counts.enable_two_pass(
        inventory.tokens['owner'],count['id'],changed))


def test_adoption_rejects_wrong_or_mixed_confirmation_and_permissions(inventory):
    product_with_shelves(inventory)
    count = legacy_count(inventory)
    denied('invalid',lambda: inventory.counts.enable_two_pass(
        inventory.tokens['owner'],count['id'],fields(
            inventory,version=count['version'],existingAmounts='front_and_back')))
    denied('forbidden',lambda: inventory.counts.enable_two_pass(
        inventory.tokens['crew'],count['id'],fields(
            inventory,version=count['version'],existingAmounts='back_stock_only')))
    denied('not_found',lambda: inventory.counts.enable_two_pass(
        inventory.second,count['id'],{
            'requestId':str(uuid4()),'expectedStoreId':inventory.stores[1],
            'version':count['version'],'existingAmounts':'back_stock_only'}))


def test_adoption_is_concurrent_and_stale_safe(inventory):
    product_with_shelves(inventory)
    count = legacy_count(inventory)
    def attempt():
        try:
            return inventory.counts.enable_two_pass(inventory.tokens['owner'],count['id'],fields(
                inventory,version=count['version'],existingAmounts='back_stock_only'))
        except IdentityError as error:
            return error.code
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _:attempt(),range(2)))
    assert sum(isinstance(item,dict) for item in results)==1
    assert results.count('conflict')==1
    with inventory.connect() as connection:
        assert connection.execute("SELECT count(*) FROM inventory_count_lines WHERE count_id=%s AND area='front'",(count['id'],)).fetchone()[0]==1


def test_catalog_expansion_adds_back_and_one_front_per_product(inventory):
    product_with_shelves(inventory,shelves=2)
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-31',workflow='back_front'))
    inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Added Product',sku='TWO-ADDED',baseUnit='kg'))
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    result = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
        inventory,version=detail['version']))
    assert result['addedProducts']==1 and result['addedLines']==2
    lines = inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
    added = [line for line in lines if line['sku']=='TWO-ADDED']
    assert sorted(line['area'] for line in added)==['back','front']


def test_single_history_remains_single_and_immutable(inventory):
    product_with_shelves(inventory)
    posted = legacy_count(inventory)
    line = inventory.counts.lines(inventory.tokens['owner'],posted['id'])['items'][0]
    saved = save(inventory,posted['id'],line,'4')['count']
    reviewed = inventory.counts.transition(inventory.tokens['owner'],posted['id'],'review',fields(
        inventory,version=saved['version']))
    posted = inventory.counts.transition(inventory.tokens['owner'],posted['id'],'post',fields(
        inventory,version=reviewed['version']))
    assert posted['workflow']=='single'
    assert (posted['backTotalLines'],posted['frontTotalLines'])==(0,0)
    comparison = inventory.counts.comparisons(inventory.tokens['owner'],posted['id'])['items'][0]
    assert comparison['quantity']=='4' and comparison['backQuantity'] is None and comparison['frontQuantity'] is None
    with pytest.raises(psycopg.errors.CheckViolation),inventory.connect() as connection:
        connection.execute("UPDATE inventory_counts SET workflow='back_front' WHERE id=%s",(posted['id'],))

    cancelled = legacy_count(inventory)
    cancelled = inventory.counts.transition(inventory.tokens['owner'],cancelled['id'],'cancel',fields(
        inventory,version=cancelled['version']))
    with pytest.raises(psycopg.errors.CheckViolation),inventory.connect() as connection:
        connection.execute("UPDATE inventory_counts SET workflow='back_front' WHERE id=%s",(cancelled['id'],))


def test_schema_and_ready_reject_missing_front_shape(inventory, monkeypatch):
    product_with_shelves(inventory)
    repository = inventory.counts.repository
    count_id = str(uuid4())
    with pytest.raises(psycopg.errors.CheckViolation),inventory.connect() as connection:
        actor = inventory.accounts.require_selected_store(
            inventory.tokens['owner'],'counts.submit',connection=connection,
            expected_store_id=inventory.stores[0])
        scope = repository.scope(connection,actor)
        repository.ensure_listings(connection,actor,{row['product_id'] for row in scope})
        connection.execute('''INSERT INTO inventory_counts
            (id,business_id,store_id,business_date,workflow,configuration_hash,started_by)
            VALUES(%s,%s,%s,'2026-10-31','single',%s,%s)''',
            (count_id,actor.business_id,actor.store_id,repository.fingerprint(scope),actor.user_id))
        repository.append_scope(connection,actor,count_id,scope,'single')
        connection.execute("UPDATE inventory_counts SET workflow='back_front',version=version+1 WHERE id=%s",(count_id,))
        connection.execute("UPDATE inventory_count_lines SET area='back' WHERE count_id=%s",(count_id,))

    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-31',workflow='back_front'))
    for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']:
        count = save(inventory,count['id'],line,'0')['count']
    with monkeypatch.context() as patch:
        patch.setattr(repository,'invalid_shape',lambda *_:True)
        denied('conflict',lambda: inventory.counts.transition(
            inventory.tokens['owner'],count['id'],'review',fields(inventory,version=count['version'])))


def test_back_container_partial_and_front_weight_sum_exactly(inventory):
    product_with_shelves(inventory)
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-31',workflow='back_front'))
    lines = inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
    back = next(line for line in lines if line['area']=='back')
    front = next(line for line in lines if line['area']=='front')
    inventory.counts.save(inventory.tokens['owner'],count['id'],back['id'],fields(
        inventory,version=back['version'],entry={
            'mode':'containers','fullContainers':2,'partialAmount':'1250','partialUnit':'g'}))
    inventory.counts.save(inventory.tokens['owner'],count['id'],front['id'],fields(
        inventory,version=front['version'],entry={'mode':'total','amount':'500','unit':'g'}))
    comparison = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert comparison['backQuantity']=='13.25'
    assert comparison['frontQuantity']=='0.5'
    assert comparison['quantity']=='13.75'
