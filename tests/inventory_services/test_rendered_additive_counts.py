"""A single-pass count stacks Container, Units and KG in up to three amount sets."""
from playwright.sync_api import expect

from tests.inventory_services.test_counts import count_lines, fields
from tests.inventory_services.test_rendered_count_measurements import remember_presenter, same_presenter, screenshot
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def additive_products(inventory):
    product = inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Bacio base',sku='ADDITIVE-BACIO',baseUnit='kg',containerAmount='2'))
    unit = next(option for option in inventory.service.packages(
        inventory.tokens['owner'],product['id'])['items'] if option['isDefault'])
    case = inventory.service.create_package(inventory.tokens['owner'],product['id'],fields(
        inventory,name='Case of six',kind='case',containedPackageId=unit['id'],containedCount=6))
    empty = inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Empty cocoa',sku='ADDITIVE-EMPTY',baseUnit='kg'))
    return product,unit,case,empty


def product_line(inventory, count, product):
    matches = [line for line in count_lines(inventory,count['id']) if line['productId']==product['id']]
    assert len(matches)==1
    return matches[0]


def assert_stacked_fields(page, width):
    screenshot(page,f'stacked-fields-{width}.png')
    labels = ['Container amount 1','Units amount 1','KG amount 1']
    inputs = [page.get_by_role('textbox',name=label,exact=True) for label in labels]
    boxes = [field.bounding_box() for field in inputs]
    assert all(box and box['height'] >= 44 for box in boxes)
    assert boxes[0]['y'] < boxes[1]['y'] < boxes[2]['y']
    assert max(box['x'] for box in boxes)-min(box['x'] for box in boxes) <= 2
    assert all(box['x'] >= 0 and box['x']+box['width'] <= width for box in boxes)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_single_count_adds_optional_amounts_keeps_drafts_and_posts_one_combined_total(page, native_inventory):
    url, inventory = native_inventory
    product, unit, case, empty = additive_products(inventory)
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url)
    page.get_by_role('button',name='Begin Count',exact=True).click()
    page.get_by_role('button',name='Start store count',exact=True).click()
    row = page.get_by_role('button',name='Count Bacio base · Unassigned',exact=True)
    expect(row).to_be_visible()
    expect(page.get_by_role('button',name='Back stock',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Front partials',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Use back stock + front partials',exact=True)).to_have_count(0)
    count = inventory.counts.dashboard(inventory.tokens['owner'])['openCount']
    assert count['workflow']=='single' and count['totalLines']==2 and count['frontTotalLines']==0
    search = page.get_by_role('textbox',name='Find a product',exact=True)
    search.fill('Bacio')
    expect(page.get_by_role('button',name='Count Empty cocoa · Unassigned',exact=True)).to_have_count(0)
    row.click()
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).to_have_value('')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    page.get_by_role('textbox',name='Container amount 1',exact=True).fill('1')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('12 kg',exact=True)).to_be_visible()
    assert_stacked_fields(page,320)
    screenshot(page,'additive-one-amount-320.png')
    page.set_viewport_size({'width':390,'height':844})
    assert_stacked_fields(page,390)
    screenshot(page,'additive-one-amount-390.png')
    page.set_viewport_size({'width':320,'height':844})
    page.get_by_role('button',name='Add another amount',exact=True).click()
    expect(page.get_by_role('textbox',name='Container amount 2',exact=True)).to_have_value('')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_enabled()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    first = product_line(inventory,count,product)
    assert first['quantity']=='12' and first['entry']['mode']=='amounts'
    assert len(first['entry']['amounts'])==1
    assert first['entry']['amounts'][0]['packages']==[{'packageId':case['id'],'count':1}]
    assert inventory.counts.detail(inventory.tokens['owner'],count['id'])['countedLines']==1

    page.get_by_role('button',name='All',exact=True).click()
    expect(search).to_have_value('Bacio')
    expect(row).to_contain_text('12 kg')
    row.click()
    remember_presenter(page)
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).to_have_value('1')
    page.get_by_role('textbox',name='KG amount 1',exact=True).fill('0.5')
    page.get_by_role('textbox',name='Units amount 1',exact=True).fill('2')
    for index, units, kg in ((2,'1','0.25'),(3,'0','0.125')):
        page.get_by_role('button',name='Add another amount',exact=True).click()
        page.get_by_role('textbox',name=f'Container amount {index}',exact=True).fill('0')
        page.get_by_role('textbox',name=f'Units amount {index}',exact=True).fill(units)
        page.get_by_role('textbox',name=f'KG amount {index}',exact=True).fill(kg)
    expect(page.get_by_role('button',name='Add another amount',exact=True)).to_have_count(0)
    expect(page.get_by_role('textbox',name='Container amount 4',exact=True)).to_have_count(0)
    expect(page.get_by_test_id('count-entry-modal').get_by_text('18.875 kg',exact=True)).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    screenshot(page,'additive-three-amounts-320.png')
    page.set_viewport_size({'width':390,'height':844})
    screenshot(page,'additive-three-amounts-390.png')
    page.set_viewport_size({'width':320,'height':844})
    page.get_by_role('button',name='Edit amount',exact=True).click()
    expect(page.get_by_role('textbox',name='Full container amount (kg)',exact=True)).to_have_value('2')
    same_presenter(page)
    page.get_by_role('button',name='Cancel',exact=True).click()
    same_presenter(page)
    expect(page.get_by_role('textbox',name='KG amount 1',exact=True)).to_have_value('0.5')
    expect(page.get_by_role('textbox',name='Units amount 1',exact=True)).to_have_value('2')
    assert product_line(inventory,count,product)==first

    page.evaluate('window.__workspaceTest.flush()')
    page.reload()
    expect(page.get_by_test_id('count-entry-modal')).to_have_count(1)
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).to_have_value('1')
    expect(page.get_by_role('textbox',name='KG amount 1',exact=True)).to_have_value('0.5')
    expect(page.get_by_role('textbox',name='Units amount 1',exact=True)).to_have_value('2')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('18.875 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    expect(search).to_have_value('Bacio')
    expect(row).to_contain_text('18.875 kg')
    saved = product_line(inventory,count,product)
    assert saved['quantity']=='18.875' and saved['version']==first['version']+1
    assert len(saved['entry']['amounts'])==9
    assert saved['entry']['amounts'][0]==first['entry']['amounts'][0]
    assert saved['entry']['amounts'][2]=={'mode':'total','amount':'0.5','unit':'kg'}
    assert saved['entry']['amounts'][1]['packages']==[{'packageId':unit['id'],'count':2}]
    row.click()
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).to_have_value('1')
    expect(page.get_by_role('textbox',name='KG amount 1',exact=True)).to_have_value('0.5')
    expect(page.get_by_role('textbox',name='Units amount 1',exact=True)).to_have_value('2')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    page.get_by_role('button',name='Close count entry',exact=True).click()
    page.get_by_role('button',name='Clear product search',exact=True).click()
    page.get_by_role('button',name='Count Empty cocoa · Unassigned',exact=True).click()
    page.get_by_role('button',name='Set count to zero',exact=True).click()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    page.get_by_role('button',name='Review count',exact=True).click()
    expect(page.get_by_text('18.875 kg',exact=True)).to_be_visible()
    expect(page.get_by_text('Previous: No previous count',exact=True)).to_have_count(2)
    page.get_by_role('button',name='Submit for review',exact=True).click()
    page.on('dialog',lambda dialog: dialog.accept())
    page.get_by_role('button',name='Finalize inventory count',exact=True).click()
    expect(page.get_by_text('Count finalized. Current inventory now shows these totals.',exact=True)).to_be_visible()
    balances = {row['productId']:row['quantity'] for row in inventory.counts.stock(inventory.tokens['owner'])['items']}
    assert balances[product['id']]=='18.875' and balances[empty['id']]=='0'
    assert product_line(inventory,count,product)['entry']==saved['entry']


def test_stacked_fields_keep_fractional_items_when_weight_is_added(page, native_inventory):
    url, inventory = native_inventory
    product = inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Dessert portions',sku='STACKED-EACH',baseUnit='each',containerAmount='12'))
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url+f'/counts/{count["id"]}')
    row = page.get_by_role('button',name='Count Dessert portions · Unassigned',exact=True)
    row.click()
    page.get_by_role('textbox',name='Container amount 1',exact=True).fill('2')
    page.get_by_role('textbox',name='Units amount 1',exact=True).fill('0.5')
    expect(page.get_by_role('textbox',name='KG amount 1',exact=True)).not_to_be_editable()
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    remember_presenter(page)
    page.get_by_role('button',name='Set item weight',exact=True).click()
    page.get_by_role('radio',name='g',exact=True).click()
    page.get_by_role('textbox',name='Weight per item',exact=True).fill('100')
    same_presenter(page)
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).to_have_value('2')
    expect(page.get_by_role('textbox',name='Units amount 1',exact=True)).to_have_value('0.5')
    same_presenter(page)
    page.get_by_role('textbox',name='KG amount 1',exact=True).fill('0.05')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('2.5 kg',exact=True)).to_be_visible()
    expect(page.get_by_test_id('count-entry-modal').get_by_text('≈ 25 items',exact=True)).to_be_visible()
    assert_stacked_fields(page,320)
    screenshot(page,'stacked-weighted-entry-320.png')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    saved = product_line(inventory,count,product)
    assert saved['quantity']=='25' and saved['quantityKg']=='2.5'
    page.get_by_role('button',name='All',exact=True).click()
    row.click()
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).to_have_value('2')
    expect(page.get_by_role('textbox',name='Units amount 1',exact=True)).to_have_value('0.5')
    expect(page.get_by_role('textbox',name='KG amount 1',exact=True)).to_have_value('0.05')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()


def test_stacked_fields_adopt_new_container_without_losing_typed_weight(page, native_inventory):
    url, inventory = native_inventory
    product = inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Caramellate',sku='STACKED-NEW-CONTAINER',baseUnit='kg'))
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-11-01'))
    page.set_viewport_size({'width':320,'height':844})
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Caramellate · Unassigned',exact=True).click()
    expect(page.get_by_role('textbox',name='Container amount 1',exact=True)).not_to_be_editable()
    page.get_by_role('textbox',name='KG amount 1',exact=True).fill('0.75')
    expect(page.get_by_role('textbox',name='KG amount 2',exact=True)).to_have_count(0)
    remember_presenter(page)
    page.get_by_role('button',name='Edit amount',exact=True).click()
    page.get_by_role('textbox',name='Full container amount (kg)',exact=True).fill('1.5')
    page.get_by_role('button',name='Save',exact=True).click()
    same_presenter(page)
    expect(page.get_by_role('textbox',name='KG amount 1',exact=True)).to_have_value('0.75')
    page.get_by_role('textbox',name='Container amount 1',exact=True).fill('2')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('3.75 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    saved = product_line(inventory,count,product)
    assert saved['quantity']=='3.75' and saved['containerAmount']=='1.5'
    assert len(saved['entry']['amounts'])==2
