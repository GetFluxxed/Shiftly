from decimal import Decimal
from uuid import uuid4

import pytest

from backend.shiftly.identity.contracts import IdentityError
from backend.shiftly.inventory.counts.validation import measurement


def fields(inventory, **values):
    return {'requestId':str(uuid4()),'expectedStoreId':inventory.stores[0],**values}


def denied(code, operation):
    with pytest.raises(IdentityError) as caught:
        operation()
    assert caught.value.code == code


def product(inventory, *, weighted=False, container=None):
    values = {'name':'Additive item','sku':str(uuid4()),'baseUnit':'each'}
    if weighted:
        values['weightPerEachKg']='0.1'
    if container is not None:
        values['containerAmount']=container
    return inventory.service.create_product(inventory.tokens['owner'],fields(inventory,**values))


def line_for(inventory,count,item):
    return next(line for line in inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
                if line['productId']==item['id'])


def test_default_count_is_single_and_completes_without_front(inventory):
    item = product(inventory)
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    assert count['workflow']=='single' and count['totalLines']==1
    assert count['frontTotalLines']==0 and count['backTotalLines']==0
    line = line_for(inventory,count,item)
    assert line['area']=='single'
    saved = inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry={'mode':'amounts','amounts':[
            {'mode':'total','amount':'2','unit':'each'},
            {'mode':'total','amount':'3','unit':'each'}]}))
    assert saved['line']['quantity']=='5'
    reviewed = inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(
        inventory,version=saved['count']['version']))
    assert reviewed['state']=='review'


def test_additive_mixed_package_each_and_mass_round_trips_in_order(inventory):
    item = product(inventory,weighted=True,container='10')
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    line = line_for(inventory,count,item)
    package=line['packages'][0]
    entry = {'mode':'amounts','amounts':[
        {'mode':'packages','packages':[{'packageId':package['id'],'count':1}],
         'partialAmount':'0','partialUnit':'each'},
        {'mode':'total','amount':'250','unit':'g'},
        {'mode':'total','amount':'2','unit':'each'}]}
    saved = inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry=entry))['line']
    assert saved['quantity']=='14.5' and saved['quantityKg']=='1.45'
    assert saved['entry']==entry
    assert inventory.counts.line(inventory.tokens['owner'],count['id'],line['id'])['entry']==entry


def test_additive_duplicate_units_remain_separate_later_amounts(inventory):
    item = product(inventory,weighted=True)
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    line = line_for(inventory,count,item)
    entry={'mode':'amounts','amounts':[
        {'mode':'total','amount':'0.1','unit':'kg'},
        {'mode':'total','amount':'0.2','unit':'kg'}]}
    saved=inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry=entry))['line']
    assert saved['quantity']=='3' and saved['quantityKg']=='0.3' and saved['entry']==entry


def test_additive_save_preserves_permission_version_and_replay_guards(inventory):
    item=product(inventory)
    count=inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    line=line_for(inventory,count,item)
    body=fields(inventory,version=line['version'],entry={'mode':'amounts','amounts':[{'mode':'total','amount':'1','unit':'each'}]})
    denied('forbidden',lambda:inventory.counts.save(inventory.tokens['noinventory'],count['id'],line['id'],body))
    saved=inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],body)
    assert inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],body)==saved
    denied('conflict',lambda:inventory.counts.save(inventory.tokens['owner'],count['id'],line['id'],fields(
        inventory,version=line['version'],entry={'mode':'amounts','amounts':[{'mode':'total','amount':'2','unit':'each'}]})))


def test_single_count_still_requires_every_location(inventory):
    item=product(inventory)
    for name in ('First location','Second location'):
        shelf=inventory.service.create_shelf(inventory.tokens['owner'],fields(inventory,name=name))
        inventory.service.place(inventory.tokens['owner'],shelf['id'],item['id'],fields(
            inventory,version=shelf['version'],active=True))
    count=inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    lines=inventory.counts.lines(inventory.tokens['owner'],count['id'])['items']
    saved=inventory.counts.save(inventory.tokens['owner'],count['id'],lines[0]['id'],fields(
        inventory,version=lines[0]['version'],entry={'mode':'amounts','amounts':[{'mode':'total','amount':'1','unit':'each'}]}))
    denied('conflict',lambda:inventory.counts.transition(inventory.tokens['owner'],count['id'],'review',fields(
        inventory,version=saved['count']['version'])))


@pytest.mark.parametrize('entry',[
    {'mode':'amounts','amounts':[]},
    {'mode':'amounts','amounts':[{'mode':'total','amount':'1','unit':'each'}]*10},
    {'mode':'amounts','amounts':[{'mode':'amounts','amounts':[{'mode':'total','amount':'1','unit':'each'}]}]},
])
def test_additive_shape_is_bounded_and_cannot_nest(entry):
    with pytest.raises(IdentityError):
        measurement(entry,{'base_unit':'each','container_amount':None,'packages':[]})


def test_additive_combined_quantity_bound_is_enforced():
    with pytest.raises(IdentityError):
        measurement({'mode':'amounts','amounts':[
            {'mode':'containers','fullContainers':1000000,'partialAmount':'0','partialUnit':'each'},
            {'mode':'containers','fullContainers':1000000,'partialAmount':'0','partialUnit':'each'}]},
            {'base_unit':'each','container_amount':Decimal('999999999'),'packages':[]})


def test_nine_flat_amounts_preserve_order_and_sum_exactly():
    amounts=[{'mode':'total','amount':str(index),'unit':'each'} for index in range(1,10)]
    quantity,entry,quantity_kg=measurement({'mode':'amounts','amounts':amounts},
        {'base_unit':'each','weight_per_each_kg':Decimal('0.1'),'container_amount':None,'packages':[]})
    assert quantity==Decimal('45') and quantity_kg==Decimal('4.5')
    assert entry=={'mode':'amounts','amounts':amounts}
