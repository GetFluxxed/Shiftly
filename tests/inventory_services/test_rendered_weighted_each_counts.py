"""Each-based inventory supports explicit weight references inside the count UI."""
import re

from playwright.sync_api import expect

from tests.inventory_services.test_counts import fields, start
from tests.inventory_services.test_rendered_count_measurements import (
    line_for, remember_presenter, same_presenter, screenshot,
)
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def each_product(i, weight=None):
    return i.service.create_product(i.tokens['owner'],fields(
        i,name='Dessert portions',sku='WEIGHTED-EACH',baseUnit='each',containerAmount='12',
        weightPerEachKg=weight))


def open_back(page, url, count):
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Count Dessert portions · Unassigned',exact=True).click()


def set_item_weight(page, grams):
    page.get_by_role('button',name='Edit amount',exact=True).click()
    expect(page.get_by_label('Full container amount (items)',exact=True)).to_have_value('12')
    page.get_by_role('radio',name='g',exact=True).click()
    page.get_by_role('textbox',name='Weight per item',exact=True).fill(grams)
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='Close measurement editor',exact=True)).to_have_count(0)


def expect_mass_and_items(page, kilograms, items, *, secondary=True):
    sheet = page.get_by_test_id('count-entry-modal')
    expect(sheet.get_by_text(f'{kilograms} kg',exact=True)).to_be_visible()
    if secondary:
        expect(sheet.get_by_text(re.compile(r'^' + r'(?:≈ )?' + re.escape(items) + r' items$'))).to_be_visible()


def test_inline_item_weight_keeps_container_size_and_converts_fractional_items_both_ways(page, native_inventory):
    url, i = native_inventory
    item = each_product(i)
    count = start(i)
    page.set_viewport_size({'width':320,'height':844})
    open_back(page,url,count)
    page.get_by_role('radio',name='Measured total',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('4.5')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    remember_presenter(page)
    page.get_by_role('button',name='Edit amount',exact=True).click()
    expect(page.get_by_label('Full container amount (items)',exact=True)).to_have_value('12')
    page.get_by_role('radio',name='g',exact=True).click()
    page.get_by_role('textbox',name='Weight per item',exact=True).fill('100')
    same_presenter(page)
    screenshot(page,'weighted-each-measurement-320.png')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('4.5')
    same_presenter(page)
    expect_mass_and_items(page,'0.45','4.5',secondary=False)
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_enabled()
    screenshot(page,'weighted-each-items-320.png')
    page.set_viewport_size({'width':390,'height':844})
    screenshot(page,'weighted-each-items-390.png')
    page.set_viewport_size({'width':320,'height':844})
    product = i.service.product(i.tokens['owner'],item['id'])
    assert product['baseUnit']=='each' and product['containerAmount']=='12'
    assert product['weightPerEachKg']=='0.1'
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    back = line_for(i,count,item)
    assert back['quantity']=='4.5' and back['quantityKg']=='0.45'
    assert back['entry']=={'mode':'total','amount':'4.5','unit':'each'}
    incomplete = i.counts.comparisons(i.tokens['owner'],count['id'])['items'][0]
    assert incomplete['quantity'] is None and incomplete['quantityKg'] is None

    page.get_by_role('button',name='Front partials',exact=True).click()
    page.get_by_role('button',name='Count Dessert portions · Front',exact=True).click()
    page.get_by_role('radio',name='Kilograms',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.45')
    expect_mass_and_items(page,'0.45','4.5')
    screenshot(page,'weighted-each-kilograms-320.png')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    front = line_for(i,count,item,'front')
    assert front['quantity']=='4.5' and front['quantityKg']=='0.45'
    assert front['entry']=={'mode':'total','amount':'0.45','unit':'kg'}
    comparison = i.counts.comparisons(i.tokens['owner'],count['id'])['items'][0]
    assert comparison['quantity']=='9' and comparison['quantityKg']=='0.9'
    assert comparison['backQuantityKg']=='0.45' and comparison['frontQuantityKg']=='0.45'


def test_weighted_packages_accept_partial_mass_and_keep_kg_in_offline_preview(page, native_inventory):
    url, i = native_inventory
    item = each_product(i,'0.1')
    count = start(i)
    open_back(page,url,count)
    page.get_by_label('Container count',exact=True).fill('2')
    page.get_by_role('button',name='Add loose items',exact=True).click()
    page.get_by_role('radio',name='Grams',exact=True).click()
    page.get_by_label('Loose items',exact=True).fill('50')
    expect_mass_and_items(page,'2.45','24.5')
    page.route('**/api/mobile/**',lambda route: route.abort())
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='Counts waiting to sync',exact=True)).to_be_visible()
    page.get_by_role('button',name='All',exact=True).click()
    row = page.get_by_role('button',name='Count Dessert portions · Unassigned',exact=True)
    expect(row).to_contain_text('2.45 kg')
    expect(row).to_contain_text('24.5 items')
    page.unroute('**/api/mobile/**')
    page.get_by_role('button',name='Reconnect to Shiftly',exact=True).click()
    expect(page.get_by_role('button',name='Back to count inventory',exact=True)).to_be_visible()
    page.get_by_role('button',name='Counts waiting to sync',exact=True).click()
    page.get_by_role('button',name='Sync now',exact=True).click()
    expect(page.get_by_text('Every saved entry has reached Shiftly.',exact=True)).to_be_visible()
    page.get_by_role('button',name='Close saved counts',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    saved = line_for(i,count,item)
    assert saved['quantity']=='24.5' and saved['quantityKg']=='2.45'
    assert saved['entry']['packages'][0]['count']==2
    assert saved['entry']['partialAmount']=='50' and saved['entry']['partialUnit']=='g'
    assert saved['packages'][0]['amount']=='12'


def test_first_item_weight_attaches_to_saved_piece_count_but_later_weight_change_stays_frozen(page, native_inventory):
    url, i = native_inventory
    item = each_product(i)
    count = start(i)
    original = line_for(i,count,item)
    i.counts.save(i.tokens['owner'],count['id'],original['id'],fields(
        i,version=original['version'],entry={'mode':'total','amount':'4','unit':'each'}))
    saved_without_weight = line_for(i,count,item)
    page.goto(url+f'/counts/{count["id"]}')
    page.get_by_role('button',name='Front partials',exact=True).click()
    page.get_by_role('button',name='Count Dessert portions · Front',exact=True).click()
    set_item_weight(page,'100')
    attached = line_for(i,count,item)
    assert attached['weightPerEachKg']=='0.1' and attached['quantityKg']=='0.4'
    for field in ('id','quantity','entry','observedBy','observedAt','containerAmount','packages'):
        assert attached[field]==saved_without_weight[field]
    assert attached['version']>saved_without_weight['version']
    page.get_by_role('radio',name='Kilograms',exact=True).click()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('0.45')
    expect_mass_and_items(page,'0.45','4.5')
    set_item_weight(page,'200')
    expect(page.get_by_text('This count keeps its original item measurement because this product already has a saved entry.',exact=True)).to_be_visible()
    assert i.service.product(i.tokens['owner'],item['id'])['weightPerEachKg']=='0.2'
    assert line_for(i,count,item)==attached
    assert line_for(i,count,item,'front')['weightPerEachKg']=='0.1'
    expect(page.get_by_role('textbox',name='Measured total',exact=True)).to_have_value('0.45')
    expect_mass_and_items(page,'0.45','4.5')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    assert line_for(i,count,item)==attached
    front = line_for(i,count,item,'front')
    assert front['quantity']=='4.5' and front['quantityKg']=='0.45'
    assert front['weightPerEachKg']=='0.1'


def test_unweighted_each_still_counts_whole_items_without_mass_conversion(page, native_inventory):
    url, i = native_inventory
    item = each_product(i)
    count = start(i)
    open_back(page,url,count)
    page.get_by_role('radio',name='Measured total',exact=True).click()
    expect(page.get_by_role('radio',name='Kilograms',exact=True)).to_have_count(0)
    expect(page.get_by_role('radio',name='Grams',exact=True)).to_have_count(0)
    page.get_by_role('textbox',name='Measured total',exact=True).fill('4.5')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    page.get_by_role('textbox',name='Measured total',exact=True).fill('4')
    expect(page.get_by_test_id('count-entry-modal').get_by_text('4 items',exact=True)).to_be_visible()
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    saved = line_for(i,count,item)
    assert saved['quantity']=='4' and saved['quantityKg'] is None
    assert saved['weightPerEachKg'] is None and saved['containerAmount']=='12'


def test_item_weight_reopens_and_switches_fractional_grams_without_decimal_drift(page, native_inventory):
    browser_errors = []
    page.on('pageerror',lambda error: browser_errors.append(str(error)))
    url, i = native_inventory
    item = each_product(i,'0.1')
    count = start(i)
    page.set_viewport_size({'width':320,'height':844})
    open_back(page,url,count)
    remember_presenter(page)
    page.get_by_role('button',name='Edit item weight',exact=True).click()
    weight = page.get_by_role('textbox',name='Weight per item',exact=True)
    units = page.get_by_role('radiogroup',name='Weight per item unit',exact=True)
    expect(weight).to_have_value('100')
    expect(page.get_by_role('textbox',name='Full container amount (items)',exact=True)).to_have_value('12')
    units.get_by_role('radio',name='kg',exact=True).click()
    expect(weight).to_have_value('0.1')
    units.get_by_role('radio',name='g',exact=True).click()
    expect(weight).to_have_value('100')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    weight.fill('0.5')
    same_presenter(page)
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_role('button',name='Close measurement editor',exact=True)).to_have_count(0)
    product = i.service.product(i.tokens['owner'],item['id'])
    assert product['weightPerEachKg']=='0.0005'
    assert product['baseUnit']=='each' and product['containerAmount']=='12'
    assert line_for(i,count,item)['weightPerEachKg']=='0.0005'
    assert line_for(i,count,item)['quantity'] is None
    same_presenter(page)
    page.get_by_role('button',name='Edit item weight',exact=True).click()
    expect(weight).to_have_value('0.5')
    units.get_by_role('radio',name='kg',exact=True).click()
    expect(weight).to_have_value('0.0005')
    units.get_by_role('radio',name='g',exact=True).click()
    expect(weight).to_have_value('0.5')
    expect(page.get_by_role('button',name='Save',exact=True)).to_be_disabled()
    same_presenter(page)
    page.get_by_role('button',name='Cancel',exact=True).click()
    assert i.service.product(i.tokens['owner'],item['id'])['weightPerEachKg']=='0.0005'
    assert browser_errors==[]
