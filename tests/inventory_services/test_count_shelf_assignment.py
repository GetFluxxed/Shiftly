from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from backend.shiftly.identity.contracts import IdentityError
from tests.inventory_services.test_counts import count_lines, fields, start, denied, complete_front_zero, post


def setup(i):
    item = i.service.create_product(i.tokens['owner'], fields(
        i, name='Unassigned cones', sku='SHELF-CONES', baseUnit='each', weightPerEachKg='0.1'))
    shelf = i.service.create_shelf(i.tokens['owner'], fields(i, name='Dry store'))
    count = start(i)
    line = next(row for row in count_lines(i, count['id']) if row['area']=='back')
    return item, shelf, count, line


def assign(i, count, line, shelf, *, token=None, body=None):
    return i.counts.assign_shelf(token or i.tokens['owner'], count['id'], line['id'], body or fields(
        i, version=line['version'], countVersion=count['version'], shelfId=shelf['id']))


def test_first_shelf_assignment_preserves_observations_and_posts_normally(inventory):
    i=inventory
    item, shelf, count, line=setup(i)
    saved=i.counts.save(i.tokens['owner'],count['id'],line['id'],fields(
        i,version=line['version'],entry={'mode':'total','amount':'0.45','unit':'kg'}))
    line,count=saved['line'],saved['count']
    front=next(row for row in count_lines(i,count['id']) if row['area']=='front')
    body=fields(i,version=line['version'],countVersion=count['version'],shelfId=shelf['id'])
    result=assign(i,count,line,shelf,body=body)
    assert assign(i,count,line,shelf,body=body)==result
    updated=result['line']
    for key in ('id','productId','quantity','quantityKg','entry','observedAt','observedBy'):
        assert updated[key]==line[key]
    assert updated['shelfId']==shelf['id'] and updated['shelfName']=='Dry store'
    assert updated['version']==line['version']+1
    assert i.counts.line(i.tokens['owner'],count['id'],front['id'])==front
    assert i.counts.detail(i.tokens['owner'],count['id'])['configurationChanged'] is False
    assert result['count']['totalLines']==count['totalLines']==2
    assert i.service.shelf(i.tokens['owner'],shelf['id'])['products']['items'][0]['id']==item['id']
    completed=complete_front_zero(i,result['count'])
    post(i,completed)
    assert i.counts.stock_detail(i.tokens['owner'],item['id'])['quantity']=='4.5'


def test_shelf_assignment_rejects_front_assigned_stale_and_foreign_shelves(inventory):
    i=inventory
    _,shelf,count,line=setup(i)
    front=next(row for row in count_lines(i,count['id']) if row['area']=='front')
    denied('conflict',lambda:assign(i,count,front,shelf))
    foreign=i.service.create_shelf(i.second,fields(i,expectedStoreId=i.stores[1],name='Other store'))
    denied('not_found',lambda:assign(i,count,line,foreign))
    denied('conflict',lambda:assign(i,{**count,'version':count['version']+1},line,shelf))
    result=assign(i,count,line,shelf)
    denied('conflict',lambda:assign(i,result['count'],result['line'],shelf))
    denied('conflict',lambda:i.counts.save(i.tokens['owner'],count['id'],line['id'],fields(
        i,version=line['version'],entry={'mode':'total','amount':'2','unit':'each'})))


def test_shelf_assignment_requires_both_capabilities_even_on_replay(inventory):
    i=inventory
    _,shelf,count,line=setup(i)
    denied('forbidden',lambda:assign(i,count,line,shelf,token=i.tokens['crew']))
    body=fields(i,version=line['version'],countVersion=count['version'],shelfId=shelf['id'])
    assign(i,count,line,shelf,token=i.tokens['manager'],body=body)
    with i.connect() as connection:
        connection.execute("UPDATE account_store_memberships SET role='crew',capabilities=%s WHERE user_id=%s",
                           (['inventory.view'],i.users['manager']))
    denied('forbidden',lambda:assign(i,count,line,shelf,token=i.tokens['manager'],body=body))


def test_shelf_assignment_never_acknowledges_unrelated_setup_changes(inventory):
    i=inventory
    item,shelf,count,line=setup(i)
    i.service.edit_product(i.tokens['owner'],item['id'],fields(
        i,version=item['version'],name='Renamed cones',sku=item['sku']))
    denied('conflict',lambda:assign(i,count,line,shelf))
    assert i.counts.line(i.tokens['owner'],count['id'],line['id'])['shelfId'] is None
    assert i.service.shelf(i.tokens['owner'],shelf['id'])['products']['items']==[]


def test_concurrent_first_assignments_choose_one_shelf_without_duplicate_locations(inventory):
    i=inventory
    _,shelf,count,line=setup(i)
    other=i.service.create_shelf(i.tokens['owner'],fields(i,name='Second shelf'))
    def attempt(target):
        try: return assign(i,count,line,target)
        except IdentityError as error: return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(attempt,[shelf,other]))
    assert sum(isinstance(result,dict) for result in results)==1
    assert 'conflict' in results
    assert len(count_lines(i,count['id']))==2
    assert i.counts.detail(i.tokens['owner'],count['id'])['configurationChanged'] is False
    with i.connect() as connection:
        assert connection.execute('SELECT count(*) FROM inventory_shelf_products WHERE active').fetchone()[0]==1


def test_database_guard_rejects_relocating_an_assigned_observation(inventory):
    i=inventory
    _,shelf,count,line=setup(i)
    assign(i,count,line,shelf)
    with pytest.raises(psycopg.errors.CheckViolation), i.connect() as connection:
        connection.execute("UPDATE inventory_count_lines SET shelf_id=NULL,shelf_name='Unassigned',version=version+1 WHERE id=%s",(line['id'],))


def test_native_shelf_assignment_route(inventory):
    i=inventory
    _,shelf,count,line=setup(i)
    response=i.client.post(f'/api/mobile/inventory/counts/{count["id"]}/lines/{line["id"]}/assign-shelf',
        headers={'Authorization':f'Bearer {i.tokens["owner"]}'},
        json=fields(i,version=line['version'],countVersion=count['version'],shelfId=shelf['id']))
    assert response.status_code==200, response.text
    assert response.json()['line']['shelfId']==shelf['id']
