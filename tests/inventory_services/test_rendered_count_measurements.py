"""Inline measurement edits retain one count presenter and existing evidence."""
import os
from pathlib import Path

from playwright.sync_api import expect

from tests.inventory_services.test_counts import count_lines, fields, setup_stock, start
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def missing_product(i):
    return i.service.create_product(i.tokens['owner'],fields(
        i,name='Caramellate',sku='INLINE-CARAMELLATE',baseUnit='kg'))


def line_for(i, count, product, area='back'):
    return next(line for line in count_lines(i,count['id'])
                if line['productId']==product['id'] and line['area']==area)


def remember_presenter(page):
    expect(page.get_by_test_id('count-entry-modal')).to_have_count(1)
    page.get_by_test_id('count-entry-modal').evaluate('(node) => { window.__inlineCountPresenter = node; }')


def same_presenter(page):
    expect(page.get_by_test_id('count-entry-modal')).to_have_count(1)
    assert page.get_by_test_id('count-entry-modal').evaluate('(node) => node === window.__inlineCountPresenter')


def screenshot(page, name):
    page.wait_for_function('''() => {
        const root = document.querySelector('[data-testid="count-entry-modal"]');
        const action = root?.querySelector('[aria-label="Save"]');
        if (!action) return false;
        const box = action.getBoundingClientRect();
        const key = [innerWidth, innerHeight, box.x, box.y, box.width, box.height].join(':');
        if (!window.__inlineMeasurementLayout || window.__inlineMeasurementLayout.key !== key) {
            window.__inlineMeasurementLayout = { key, since: performance.now() };
            return false;
        }
        return performance.now() - window.__inlineMeasurementLayout.since > 400
            && box.x >= 0 && box.right <= innerWidth && box.y >= 0 && box.bottom <= innerHeight;
    }''')
    directory = os.environ.get('INVENTORY_SCREENSHOT_DIR')
    if directory:
        Path(directory).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(directory)/name),full_page=False,animations='disabled')


def test_inline_measurement_cancel_keeps_typed_count_and_presenter(page, native_inventory):
    url, i = native_inventory
    item = missing_product(i)
    count = start(i)
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.75')
    remember_presenter(page)
    page.get_by_role('button',name='Edit amount',exact=True).click()
    expect(page.get_by_label('Full container amount (kg)',exact=True)).to_have_value('')
    same_presenter(page)
    page.get_by_label('Full container amount (kg)',exact=True).fill('1.5')
    page.get_by_role('button',name='Cancel',exact=True).click()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    same_presenter(page)
    assert i.service.product(i.tokens['owner'],item['id'])['containerAmount'] is None
    assert line_for(i,count,item)['quantity'] is None
    assert i.counts.detail(i.tokens['owner'],count['id'])['countedLines']==0


def test_inline_measurement_save_updates_available_package_without_rewriting_observations(page, native_inventory):
    url, i = native_inventory
    recorded, _ = setup_stock(i)
    item = missing_product(i)
    count = start(i)
    recorded_line = line_for(i,count,recorded)
    i.counts.save(i.tokens['owner'],count['id'],recorded_line['id'],fields(
        i,version=recorded_line['version'],entry={'mode':'containers','fullContainers':2,
                                               'partialAmount':'0','partialUnit':'kg'}))
    preserved = line_for(i,count,recorded)
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.75')
    remember_presenter(page)
    page.get_by_role('button',name='Edit amount',exact=True).click()
    page.get_by_label('Full container amount (kg)',exact=True).fill('1.5')
    same_presenter(page)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_visible()
    screenshot(page,'count-inline-measurement-320.png')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    same_presenter(page)
    expect(page.get_by_role('radio',name='Packages',exact=True)).to_be_visible()
    page.get_by_role('radio',name='Packages',exact=True).click()
    page.get_by_label('Container count',exact=True).fill('2')
    page.get_by_role('button',name='Add loose or partial',exact=True).click()
    page.get_by_label('Loose or partial',exact=True).fill('0.25')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('3.25 kg',exact=True)).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    screenshot(page,'count-inline-updated-package-320.png')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_test_id('count-entry-modal')).to_have_count(0)
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    saved = line_for(i,count,item)
    assert saved['quantity']=='3.25' and saved['containerAmount']=='1.5'
    assert saved['entry']['mode']=='packages' and saved['entry']['packages'][0]['count']==2
    assert line_for(i,count,item,'front')['quantity'] is None
    assert line_for(i,count,recorded)==preserved
    assert i.counts.dashboard(i.tokens['owner'])['openCount']['id']==count['id']
    assert all(row['quantity'] is None for row in i.counts.stock(i.tokens['owner'])['items'])


def test_inline_measurement_retry_updates_count_without_repeating_product_write(page, native_inventory):
    url, i = native_inventory
    item = missing_product(i)
    count = start(i)
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.75')
    remember_presenter(page)
    page.get_by_role('button',name='Edit amount',exact=True).click()
    page.get_by_label('Full container amount (kg)',exact=True).fill('1.5')
    product_writes = []
    page.on('request',lambda request: product_writes.append(request.post_data)
            if request.method=='POST' and request.url.endswith(f'/inventory/products/{item["id"]}') else None)
    refresh_path = f'**/api/mobile/inventory/counts/{count["id"]}/include-catalog'
    page.route(refresh_path,lambda route: route.fulfill(status=503,json={'error':'Count refresh temporarily unavailable.'}))
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='Retry count update',exact=True)).to_be_visible()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Close count entry',exact=True)).to_be_enabled()
    same_presenter(page)
    assert len(product_writes)==1
    assert i.service.product(i.tokens['owner'],item['id'])['containerAmount']=='1.5'
    assert line_for(i,count,item)['containerAmount'] is None
    page.unroute(refresh_path)
    page.get_by_role('button',name='Retry count update',exact=True).click()
    expect(page.get_by_role('button',name='Retry count update',exact=True)).to_have_count(0)
    expect(page.get_by_role('radio',name='Packages',exact=True)).to_be_visible()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.75')
    same_presenter(page)
    assert len(product_writes)==1
    assert line_for(i,count,item)['containerAmount']=='1.5'
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    assert line_for(i,count,item)['quantity']=='0.75'


def test_open_count_entry_cannot_silently_save_using_a_refreshed_package_size(page, native_inventory):
    url, i = native_inventory
    item, _ = setup_stock(i)
    count = start(i)
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    page.get_by_label('Container count',exact=True).fill('2')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('12 kg',exact=True)).to_be_visible()
    remember_presenter(page)
    i.service.edit_product(i.tokens['owner'],item['id'],fields(
        i,version=item['version'],name=item['name'],sku=item['sku'],containerAmount='7'))
    latest = i.counts.detail(i.tokens['owner'],count['id'])
    i.counts.include_catalog(i.tokens['owner'],count['id'],fields(i,version=latest['version']))
    page.get_by_role('button',name='Edit amount',exact=True).click()
    expect(page.get_by_label('Full container amount (kg)',exact=True)).to_have_value('7')
    page.get_by_role('button',name='Cancel',exact=True).click()
    expect(page.get_by_test_id('count-entry-modal').get_by_text('12 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('alert')).to_contain_text('changed')
    same_presenter(page)
    assert line_for(i,count,item)['quantity'] is None
    assert i.counts.detail(i.tokens['owner'],count['id'])['countedLines']==0


def test_inline_front_edit_keeps_original_reference_for_previously_observed_product(page, native_inventory):
    url, i = native_inventory
    item, _ = setup_stock(i)
    count = start(i)
    back = line_for(i,count,item)
    i.counts.save(i.tokens['owner'],count['id'],back['id'],fields(
        i,version=back['version'],entry={'mode':'containers','fullContainers':2,
                                       'partialAmount':'0','partialUnit':'kg'}))
    preserved = line_for(i,count,item)
    assert preserved['quantity']=='12' and preserved['containerAmount']=='6'
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Front partials',exact=True).click()
    page.get_by_role('button',name='Count White Quella · Front',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.25')
    remember_presenter(page)
    page.get_by_role('button',name='Edit amount',exact=True).click()
    expect(page.get_by_label('Full container amount (kg)',exact=True)).to_have_value('6')
    page.get_by_label('Full container amount (kg)',exact=True).fill('7')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_text('This count keeps its original item measurement because this product already has a saved entry.',exact=True)).to_be_visible()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.25')
    same_presenter(page)
    assert i.service.product(i.tokens['owner'],item['id'])['containerAmount']=='7'
    assert line_for(i,count,item)==preserved
    assert line_for(i,count,item,'front')['containerAmount']=='6'
    assert line_for(i,count,item,'front')['quantity'] is None
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    assert line_for(i,count,item)==preserved
    front = line_for(i,count,item,'front')
    assert front['quantity']=='0.25' and front['containerAmount']=='6'
    assert front['entry']=={'mode':'total','amount':'0.25','unit':'kg'}
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity'] is None
