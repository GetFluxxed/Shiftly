from uuid import uuid4

import pytest

from backend.shiftly.identity.contracts import IdentityError


def fields(inventory, **values):
    return {'requestId':str(uuid4()),'expectedStoreId':inventory.stores[0],**values}


def denied(code, operation):
    with pytest.raises(IdentityError) as caught:
        operation()
    assert caught.value.code == code


def product(inventory, *, weight='0.1', container=None):
    values = {'name':'Weighted each','sku':str(uuid4()),'baseUnit':'each','weightPerEachKg':weight}
    if container is not None:
        values['containerAmount']=container
    return inventory.service.create_product(inventory.tokens['owner'],fields(inventory,**values))


def start_and_lines(inventory, item):
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-10-31',workflow='back_front'))
    lines = [line for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
             if line['productId']==item['id']]
    return count,lines


def save(inventory,count,line,entry):
    return inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry=entry))


def test_fractional_each_and_mass_entries_preserve_exact_mass(inventory):
    item = product(inventory,weight='0.3')
    count,lines = start_and_lines(inventory,item)
    back = next(line for line in lines if line['area']=='back')
    saved = save(inventory,count,back,{'mode':'total','amount':'1','unit':'kg'})
    assert saved['line']['quantity']=='3.333333333'
    assert saved['line']['quantityKg']=='1'
    assert saved['line']['entry']=={'mode':'total','amount':'1','unit':'kg'}
    incomplete = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert incomplete['quantity'] is None and incomplete['quantityKg'] is None
    assert incomplete['backQuantityKg']=='1' and incomplete['frontQuantityKg'] is None
    front = next(line for line in lines if line['area']=='front')
    saved_front = save(inventory,saved['count'],front,{'mode':'total','amount':'4.5','unit':'each'})
    assert saved_front['line']['quantity']=='4.5'
    assert saved_front['line']['quantityKg']=='1.35'
    comparison = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert comparison['quantity']=='7.833333333' and comparison['quantityKg']=='2.35'
    assert comparison['backQuantityKg']=='1' and comparison['frontQuantityKg']=='1.35'


def test_weighted_each_accepts_nine_places_and_rejects_mass_that_rounds_to_zero(inventory):
    item = product(inventory,weight='0.1')
    count,lines = start_and_lines(inventory,item)
    back = next(line for line in lines if line['area']=='back')
    saved = save(inventory,count,back,{'mode':'total','amount':'1.123456789','unit':'each'})['line']
    assert saved['quantity']=='1.123456789' and saved['quantityKg']=='0.112345679'
    front = next(line for line in lines if line['area']=='front')
    denied('invalid',lambda: save(inventory,count,front,{'mode':'total','amount':'0.000000001','unit':'g'}))


def test_grams_round_to_authoritative_kg_before_item_conversion(inventory):
    item = product(inventory,weight='0.1')
    count,lines = start_and_lines(inventory,item)
    line = next(line for line in lines if line['area']=='back')
    saved = save(inventory,count,line,{'mode':'total','amount':'0.0000006','unit':'g'})['line']
    assert saved['quantity']=='0.00000001' and saved['quantityKg']=='0.000000001'


def test_large_weighted_each_projection_uses_separate_mass_range(inventory):
    item = product(inventory,weight='999999999')
    count,lines = start_and_lines(inventory,item)
    for line in lines:
        result = save(inventory,count,line,{'mode':'total','amount':'999999999' if line['area']=='back' else '0','unit':'each'})
        count = result['count']
    comparison = inventory.counts.comparisons(inventory.tokens['owner'],count['id'])['items'][0]
    assert comparison['quantityKg']=='999999998000000001'
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(inventory,version=count['version']))
    inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',fields(inventory,version=reviewed['version']))
    stock = inventory.counts.stock(inventory.tokens['owner'])['items'][0]
    location = inventory.counts.stock_detail(inventory.tokens['owner'],item['id'])['locations']['items'][0]
    assert stock['quantityKg']=='999999998000000001'
    assert location['quantityKg'] in ('0','999999998000000001')


def test_large_container_mass_uses_high_precision_through_history(inventory):
    item = product(inventory,weight='999999999.999999999',container='999999999')
    count,lines = start_and_lines(inventory,item)
    back = next(line for line in lines if line['area']=='back')
    saved = save(inventory,count,back,{'mode':'containers','fullContainers':1000000,
        'partialAmount':'1','partialUnit':'kg'})
    assert saved['line']['quantityKg']=='999999998999999999000001.001'
    count = saved['count']
    front = next(line for line in lines if line['area']=='front')
    count = save(inventory,count,front,{'mode':'total','amount':'0','unit':'each'})['count']
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(inventory,version=count['version']))
    inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',fields(inventory,version=reviewed['version']))
    assert inventory.counts.stock(inventory.tokens['owner'])['items'][0]['quantityKg']=='999999998999999999000001.001'


def test_weighted_each_packages_accept_mass_partial(inventory):
    item = product(inventory,weight='0.1',container='10')
    count,lines = start_and_lines(inventory,item)
    line = next(line for line in lines if line['area']=='back')
    package = line['packages'][0]
    saved = save(inventory,count,line,{'mode':'packages','packages':[{'packageId':package['id'],'count':1}],
        'partialAmount':'250','partialUnit':'g'})['line']
    assert saved['quantity']=='12.5' and saved['quantityKg']=='1.25'


def test_zero_mass_and_unweighted_each_rules(inventory):
    item = product(inventory)
    count,lines = start_and_lines(inventory,item)
    line = next(line for line in lines if line['area']=='back')
    assert save(inventory,count,line,{'mode':'total','amount':'0','unit':'kg'})['line']['quantity']=='0'
    other = inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Plain each',sku=str(uuid4()),baseUnit='each'))
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    count = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
        inventory,version=detail['version']))
    plain = next(line for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
                 if line['productId']==other['id'])
    denied('invalid',lambda: save(inventory,count,plain,{'mode':'total','amount':'1','unit':'kg'}))
    denied('invalid',lambda: save(inventory,count,plain,{'mode':'total','amount':'1.5','unit':'each'}))


def test_weight_only_applies_to_each_products_and_is_store_authorized(inventory):
    denied('invalid',lambda: inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Mass',sku=str(uuid4()),baseUnit='kg',weightPerEachKg='0.1')))
    denied('forbidden',lambda: inventory.service.create_product(inventory.tokens['crew'],fields(
        inventory,name='No access',sku=str(uuid4()),baseUnit='each',weightPerEachKg='0.1')))


def test_first_weight_attachment_preserves_observation_then_freezes(inventory):
    item = product(inventory,weight=None)
    count,lines = start_and_lines(inventory,item)
    back = next(line for line in lines if line['area']=='back')
    observed = save(inventory,count,back,{'mode':'total','amount':'2','unit':'each'})
    current = inventory.service.product(inventory.tokens['owner'],item['id'])
    attached = inventory.service.edit_product(inventory.tokens['owner'],item['id'],fields(
        inventory,name=current['name'],sku=current['sku'],version=current['version'],weightPerEachKg='0.1'))
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    reconciled = inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(
        inventory,version=detail['version']))
    lines = [line for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items'] if line['productId']==item['id']]
    saved = next(line for line in lines if line['id']==back['id'])
    assert saved['quantity']=='2' and saved['entry']==observed['line']['entry'] and saved['quantityKg']=='0.2'
    assert saved['weightPerEachKg']=='0.1' and saved['version']==observed['line']['version']+1
    changed = inventory.service.edit_product(inventory.tokens['owner'],item['id'],fields(
        inventory,name=attached['name'],sku=attached['sku'],version=attached['version'],weightPerEachKg='0.2'))
    detail = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    inventory.counts.include_catalog(inventory.tokens['owner'],count['id'],fields(inventory,version=detail['version']))
    frozen = inventory.counts.line(inventory.tokens['owner'],count['id'],back['id'])
    assert changed['weightPerEachKg']=='0.2' and frozen['weightPerEachKg']=='0.1' and frozen['quantityKg']=='0.2'


def test_stock_and_posted_location_keep_expected_weight_projections(inventory):
    item = product(inventory,weight='0.125')
    count,lines = start_and_lines(inventory,item)
    for line in lines:
        result = save(inventory,count,line,{'mode':'total','amount':'3' if line['area']=='back' else '0','unit':'each'})
        count = result['count']
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(inventory,version=count['version']))
    inventory.counts.transition(inventory.tokens['owner'],count['id'],'post',fields(inventory,version=reviewed['version']))
    stock = inventory.counts.stock(inventory.tokens['owner'])['items'][0]
    assert stock['quantity']=='3' and stock['quantityKg']=='0.375'
    location = inventory.counts.stock_detail(inventory.tokens['owner'],item['id'])['locations']['items'][0]
    assert location['weightPerEachKg']=='0.125' and location['quantityKg'] in ('0','0.375')
