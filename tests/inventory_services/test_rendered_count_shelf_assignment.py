"""An unassigned count line can receive a shelf without losing its draft."""
import os
from pathlib import Path

from playwright.sync_api import expect

from tests.inventory_services.test_counts import fields, setup_stock, start
from tests.inventory_services.test_rendered_count_measurements import (
    line_for, missing_product, remember_presenter, same_presenter,
)
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def shelf_screenshot(page, name):
    page.wait_for_function('''() => {
        const root = document.querySelector('[data-testid="count-entry-modal"]');
        const action = root?.querySelector('[aria-label="Assign shelf"]');
        if (!action) return false;
        const box = action.getBoundingClientRect();
        const key = [innerWidth, innerHeight, box.x, box.y, box.width, box.height].join(':');
        if (!window.__shelfPickerLayout || window.__shelfPickerLayout.key !== key) {
            window.__shelfPickerLayout = { key, since: performance.now() };
            return false;
        }
        return performance.now() - window.__shelfPickerLayout.since > 400
            && box.x >= 0 && box.right <= innerWidth && box.y >= 0 && box.bottom <= innerHeight;
    }''')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if directory := os.environ.get('INVENTORY_SCREENSHOT_DIR'):
        Path(directory).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(directory)/name),full_page=False,animations='disabled')


def test_inline_shelf_assignment_keeps_typed_quantity_and_count_scope(page, native_inventory):
    url, i = native_inventory
    _, shelves = setup_stock(i)
    for index in range(2,22):
        i.service.create_shelf(i.tokens['owner'],fields(i,name=f'Shelf {index}'))
    item = missing_product(i)
    count = start(i)
    before = line_for(i,count,item)
    front_before = line_for(i,count,item,'front')
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.75')
    remember_presenter(page)
    page.get_by_role('button',name='Assign shelf',exact=True).click()
    expect(page.get_by_label('Find a shelf',exact=True)).to_be_visible()
    same_presenter(page)
    page.get_by_role('radio',name='Shelf 1',exact=True).click()
    shelf_screenshot(page,'count-assign-shelf-320.png')
    page.set_viewport_size({'width':390,'height':844})
    shelf_screenshot(page,'count-assign-shelf-390.png')
    page.set_viewport_size({'width':320,'height':844})
    page.get_by_role('button',name='Assign shelf',exact=True).click()
    expect(page.get_by_role('button',name='Close shelf picker',exact=True)).to_have_count(0)
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('Back stock · Shelf 1',exact=True)).to_be_visible()
    same_presenter(page)
    expect(page.get_by_role('button',name='Assign shelf',exact=True)).to_have_count(0)
    current = i.counts.detail(i.tokens['owner'],count['id'])
    assigned = line_for(i,count,item)
    assert current['configurationChanged'] is False
    assert current['totalLines']==count['totalLines'] and current['totalProducts']==count['totalProducts']
    assert assigned['id']==before['id'] and assigned['shelfId']==shelves[0]['id']
    assert assigned['shelfName']=='Shelf 1' and assigned['quantity'] is None
    assert line_for(i,count,item,'front')==front_before
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    assert line_for(i,count,item)['quantity']=='0.75'
    assert i.counts.detail(i.tokens['owner'],count['id'])['configurationChanged'] is False
    page.get_by_role('button',name='Front partials',exact=True).click()
    page.get_by_role('button',name='Count Caramellate · Front',exact=True).click()
    expect(page.get_by_role('button',name='Assign shelf',exact=True)).to_have_count(0)
    assert i.counts.dashboard(i.tokens['owner'])['openCount']['id']==count['id']


def test_lost_shelf_response_keeps_retry_identity_and_refreshes_without_reposting(page, native_inventory):
    url, i = native_inventory
    _, shelves = setup_stock(i)
    for index in range(2,22):
        i.service.create_shelf(i.tokens['owner'],fields(i,name=f'Shelf {index}'))
    item = missing_product(i)
    count = start(i)
    original = line_for(i,count,item)
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.75')
    remember_presenter(page)
    page.get_by_role('button',name='Assign shelf',exact=True).click()
    page.get_by_role('radio',name='Shelf 1',exact=True).click()
    shelf_screenshot(page,'count-assign-shelf-sorted-320.png')

    attempted_bodies = []
    assignment_path = f'**/api/mobile/inventory/counts/{count["id"]}/lines/{original["id"]}/assign-shelf'

    def lose_assignment_response(route):
        attempted_bodies.append(route.request.post_data_json)
        response = route.fetch()
        assert response.status==200
        route.fulfill(status=503,json={'error':'Shelf confirmation temporarily unavailable.'})

    page.route(assignment_path,lose_assignment_response)
    page.get_by_role('button',name='Assign shelf',exact=True).click()
    expect(page.get_by_role('button',name='Retry assignment',exact=True)).to_be_enabled()
    expect(page.get_by_role('button',name='Close shelf picker',exact=True)).to_be_enabled()
    expect(page.get_by_role('button',name='Cancel',exact=True)).to_be_enabled()
    expect(page.get_by_role('radio',name='Shelf 1',exact=True)).to_be_checked()
    expect(page.get_by_role('radio',name='Shelf 2',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Retry shelves',exact=True)).to_have_count(0)
    same_presenter(page)
    committed = line_for(i,count,item)
    assert committed['shelfId']==shelves[0]['id'] and committed['quantity'] is None
    assert len(attempted_bodies)==1
    page.get_by_role('button',name='Retry assignment',exact=True).click()
    expect(page.get_by_role('button',name='Retry assignment',exact=True)).to_be_enabled()
    assert len(attempted_bodies)==2 and attempted_bodies[0]==attempted_bodies[1]
    assert line_for(i,count,item)==committed

    page.get_by_role('button',name='Close shelf picker',exact=True).click()
    expect(page.get_by_role('button',name='Retry count update',exact=True)).to_be_visible()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Edit amount',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Assign shelf',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Close count entry',exact=True)).to_be_enabled()
    same_presenter(page)
    page.get_by_role('button',name='Retry count update',exact=True).click()
    expect(page.get_by_role('button',name='Retry count update',exact=True)).to_have_count(0)
    expect(page.get_by_test_id('count-entry-modal').get_by_text('Back stock · Shelf 1',exact=True)).to_be_visible()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_enabled()
    expect(page.get_by_role('button',name='Assign shelf',exact=True)).to_have_count(0)
    same_presenter(page)
    assert len(attempted_bodies)==2
    assert line_for(i,count,item)==committed
    assert i.counts.detail(i.tokens['owner'],count['id'])['configurationChanged'] is False
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    assert line_for(i,count,item)['quantity']=='0.75'
    assert len(attempted_bodies)==2
