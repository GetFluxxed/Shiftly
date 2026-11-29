"""Draft catalog changes and cancellation keep the counter's existing evidence."""
from playwright.sync_api import expect

from tests.inventory_services.test_counts import count_lines, fields, setup_stock, start
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def edit_container(i, product, amount):
    return i.service.edit_product(i.tokens['owner'],product['id'],fields(
        i,version=product['version'],name=product['name'],sku=product['sku'],containerAmount=amount))


def line_for(i, count_id, product_id, area='back'):
    return next(line for line in count_lines(i,count_id)
                if line['productId']==product_id and line['area']==area)


def test_mid_count_catalog_refresh_updates_only_unobserved_products_and_adds_both_passes(page, native_inventory):
    url, i = native_inventory
    recorded, _ = setup_stock(i)
    missing = i.service.create_product(i.tokens['owner'],fields(
        i,name='Caramellate',sku='REFRESH-CARAMELLATE',baseUnit='kg'))
    count = start(i)
    missing_before = line_for(i,count['id'],missing['id'])
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    page.get_by_label('Container count',exact=True).fill('2')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    recorded_before = line_for(i,count['id'],recorded['id'])
    assert recorded_before['quantity']=='12' and recorded_before['containerAmount']=='6'

    edit_container(i,recorded,'7')
    edit_container(i,missing,'1.5')
    page.get_by_role('button',name='Count options',exact=True).click()
    page.get_by_role('button',name='Add product',exact=True).click()
    page.get_by_label('Product name',exact=True).fill('New sugar')
    page.get_by_label('SKU',exact=True).fill('REFRESH-SUGAR')
    page.get_by_role('button',name='Kilograms',exact=True).click()
    page.get_by_label('Full container amount (kg)',exact=True).fill('2')
    page.get_by_role('button',name='Create product',exact=True).click()
    expect(page.get_by_role('button',name='Save company product',exact=True)).to_be_visible()
    added = i.service.lookup_product(i.tokens['owner'],sku='REFRESH-SUGAR')['product']
    page.get_by_role('button',name='Back to count entries',exact=True).first.click()
    expect(page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Count New sugar · Unassigned',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role('button',name='Count New sugar · Unassigned',exact=True)).to_be_visible()
    current = i.counts.detail(i.tokens['owner'],count['id'])
    assert current['state']=='draft' and current['totalProducts']==3
    assert current['backTotalLines']==3 and current['frontTotalLines']==3
    assert current['configurationChanged'] is False
    assert line_for(i,count['id'],recorded['id'])==recorded_before
    refreshed = line_for(i,count['id'],missing['id'])
    assert refreshed['id']==missing_before['id'] and refreshed['quantity'] is None
    assert refreshed['containerAmount']=='1.5'
    assert {line['area'] for line in count_lines(i,count['id']) if line['productId']==added['id']}=={'back','front'}

    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    page.get_by_label('Container count',exact=True).fill('2')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('3 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    page.get_by_role('button',name='All',exact=True).click()
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    expect(page.get_by_label('Container count',exact=True)).to_have_value('2')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('12 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Close count entry',exact=True).click()
    page.get_by_role('button',name='Front partials',exact=True).click()
    expect(page.get_by_role('button',name='Count Caramellate · Front',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Count New sugar · Front',exact=True)).to_be_visible()
    assert i.counts.dashboard(i.tokens['owner'])['openCount']['id']==count['id']
    assert all(item['quantity'] is None for item in i.counts.stock(i.tokens['owner'])['items'])


def test_cancel_is_reachable_from_unfinished_back_with_incompatible_shelf_change(page, native_inventory):
    url, i = native_inventory
    product, _ = setup_stock(i)
    count = start(i)
    page.goto(url+f'/counts/{count["id"]}')
    expect(page.get_by_role('button',name='Continue to front partials',exact=True)).to_be_disabled()
    extra = i.service.create_shelf(i.tokens['owner'],fields(i,name='Changed location'))
    i.service.place(i.tokens['owner'],extra['id'],product['id'],fields(i,version=extra['version'],active=True))
    page.reload()
    expect(page.get_by_role('button',name='Count options',exact=True)).to_be_visible()
    assert i.counts.detail(i.tokens['owner'],count['id'])['configurationChanged'] is True
    page.get_by_role('button',name='Count options',exact=True).click()
    page.once('dialog',lambda dialog: dialog.accept())
    page.get_by_role('button',name='Cancel count',exact=True).click()
    expect(page.get_by_role('button',name='Start store count',exact=True)).to_be_visible()
    assert i.counts.detail(i.tokens['owner'],count['id'])['state']=='cancelled'
    assert i.counts.dashboard(i.tokens['owner'])['openCount'] is None
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity'] is None


def test_cancel_preserves_queued_old_package_measurement_before_closing_count(page, native_inventory):
    url, i = native_inventory
    product, _ = setup_stock(i)
    count = start(i)
    page.goto(url+f'/counts/{count["id"]}')
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True)).to_be_visible()
    page.route('**/api/mobile/**',lambda route: route.abort())
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    page.get_by_label('Container count',exact=True).fill('1')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='Counts waiting to sync',exact=True)).to_be_visible()
    edit_container(i,product,'7')

    held = []
    def hold_save(route):
        if route.request.method=='POST':
            held.append(route)
        else:
            route.continue_()
    page.route(f'**/api/mobile/inventory/counts/{count["id"]}/lines/*',hold_save)
    page.unroute('**/api/mobile/**')
    with page.expect_request(lambda request: request.method=='POST'
                             and f'/counts/{count["id"]}/lines/' in request.url):
        page.get_by_role('button',name='Reconnect to Shiftly',exact=True).click()
        expect(page.get_by_role('button',name='Back to count inventory',exact=True)).to_be_visible()
        page.get_by_role('button',name='Count options',exact=True).click()
        page.once('dialog',lambda dialog: dialog.accept())
        page.get_by_role('button',name='Cancel count',exact=True).click()
    expect(page.get_by_role('button',name='Cancel count',exact=True)).to_be_disabled()
    assert len(held)==1
    assert i.counts.detail(i.tokens['owner'],count['id'])['state']=='draft'
    assert line_for(i,count['id'],product['id'])['quantity'] is None
    held.pop().continue_()
    expect(page.get_by_role('button',name='Start store count',exact=True)).to_be_visible()
    cancelled = i.counts.detail(i.tokens['owner'],count['id'])
    saved = line_for(i,count['id'],product['id'])
    assert cancelled['state']=='cancelled'
    assert saved['quantity']=='6' and saved['containerAmount']=='6'
    assert saved['entry']['mode']=='packages' and saved['entry']['packages'][0]['count']==1
    assert saved['packages'][0]['amount']=='6'
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity'] is None

    page.get_by_role('button',name='Start store count',exact=True).click()
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    fresh = i.counts.dashboard(i.tokens['owner'])['openCount']
    assert fresh['id']!=count['id']
    # New UI-started counts use the one-pass shelf workflow; the cancelled
    # two-pass count above deliberately retains its original back entry.
    assert fresh['workflow']=='single'
    fresh_line = line_for(i,fresh['id'],product['id'],area='single')
    assert fresh_line['containerAmount']=='7' and fresh_line['quantity'] is None
    assert fresh_line['packages'][0]['amount']=='7'
