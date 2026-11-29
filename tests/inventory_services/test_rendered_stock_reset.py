"""Owner reset confirmation against the real native screen and disposable database."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.inventory_services.test_counts import fields, observe_all, post, setup_stock, start
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def open_reset(page, url):
    page.set_viewport_size({'width': 390, 'height': 844})
    page.goto(url + '/stock')
    page.get_by_role('button', name='Reset inventory', exact=True).click()
    expect(page.get_by_test_id('stock-reset-modal')).to_be_visible()
    return page.get_by_role('button', name='Reset quantities to zero', exact=True)


def test_owner_reset_cancels_then_resets_all_products_despite_filters(page, native_inventory):
    url, i = native_inventory
    product, shelves = setup_stock(i)
    other = i.service.create_product(i.tokens['owner'], fields(
        i, name='Another ingredient', sku='RESET-OTHER', baseUnit='kg', containerAmount='2'))
    count = post(i, observe_all(i, start(i), amount='13.25'))
    unknown = i.service.create_product(i.tokens['owner'], fields(
        i, name='Uncounted ingredient', sku='RESET-UNKNOWN', baseUnit='kg'))
    shelf = i.service.shelf(i.tokens['owner'], shelves[0]['id'])
    i.service.place(i.tokens['owner'], shelf['id'], unknown['id'], fields(i, version=shelf['version'], active=True))
    page.set_viewport_size({'width': 390, 'height': 844})
    page.goto(url + '/stock')
    page.get_by_role('button', name='Search and shelf filters', exact=True).click()
    page.get_by_label('Find a product or SKU', exact=True).fill('White')
    page.get_by_role('button', name='Search inventory', exact=True).click()
    expect(page.get_by_role('button', name='View stock: Another ingredient. 13.25 kg', exact=True)).to_have_count(0)
    page.get_by_role('button', name='Reset inventory', exact=True).click()
    modal = page.get_by_test_id('stock-reset-modal')
    confirm = page.get_by_role('button', name='Reset quantities to zero', exact=True)
    expect(confirm).to_be_enabled()
    expect(modal.get_by_role('heading', name='2 products affected', exact=True)).to_be_visible()
    expect(modal).to_contain_text('first')
    expect(modal).to_contain_text('hidden by the current search or shelf filter')
    for width in (320, 390, 1024):
        page.set_viewport_size({'width': width, 'height': 844})
        page.wait_for_function("!document.getAnimations().some(animation => animation.playState === 'running')")
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert modal.evaluate('(element) => element.scrollWidth <= element.clientWidth')
        if directory := os.environ.get('INVENTORY_SCREENSHOT_DIR'):
            page.screenshot(path=str(Path(directory) / f'stock-reset-{width}.png'))
    page.get_by_role('button', name='Cancel', exact=True).click()
    expect(modal).to_have_count(0)
    assert i.counts.stock_detail(i.tokens['owner'], product['id'])['quantity'] == '13.25'
    page.get_by_role('button', name='Reset inventory', exact=True).click()
    confirm.click()
    expect(modal).to_have_count(0)
    expect(page.get_by_text('2 quantities were reset to zero at first.', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='View stock: White Quella. 0 kg', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='View stock: Another ingredient. 0 kg', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='View stock: Uncounted ingredient. N/A kg', exact=True)).to_be_visible()
    assert i.counts.stock_detail(i.tokens['owner'], other['id'])['countId'] == count['id']
    assert i.counts.detail(i.tokens['owner'], count['id'])['state'] == 'posted'


@pytest.mark.parametrize('role', ['crew', 'manager', 'admin'])
def test_reset_button_is_absent_for_nonowners(page, native_inventory, role):
    url, i = native_inventory
    setup_stock(i)
    if role != 'crew':
        # The native workbench selects this token for non-crew journeys. Use a
        # valid existing account so this verifies role visibility, not lockout.
        i.tokens['owner'] = i.tokens['delegate' if role == 'admin' else 'manager']
    page.goto(url + '/stock' + ('?crew' if role == 'crew' else ''))
    expect(page.get_by_role('heading', name='Current inventory.', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='View stock: White Quella. N/A kg', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Reset inventory', exact=True)).to_have_count(0)


def test_open_count_blocks_reset_and_empty_stock_cannot_reset(page, native_inventory):
    url, i = native_inventory
    confirm = open_reset(page, url)
    expect(page.get_by_text('There are no current product quantities to reset.', exact=True)).to_be_visible()
    expect(confirm).to_be_disabled()
    page.get_by_role('button', name='Cancel', exact=True).click()
    setup_stock(i)
    post(i, observe_all(i, start(i)))
    start(i)
    page.get_by_role('button', name='Reset inventory', exact=True).click()
    expect(page.get_by_text('A physical count is in progress. Finish or cancel that count before resetting inventory.', exact=True)).to_be_visible()
    expect(confirm).to_be_disabled()


def test_pending_reset_cannot_be_dismissed_and_lost_response_retries_once(page, native_inventory):
    url, i = native_inventory
    setup_stock(i)
    post(i, observe_all(i, start(i)))
    confirm = open_reset(page, url)
    expect(confirm).to_be_enabled()
    held = []
    page.route('**/api/mobile/inventory/stock/reset', lambda route: held.append(route), times=1)
    confirm.click()
    expect(page.get_by_role('button', name='Cancel', exact=True)).to_be_disabled()
    expect(page.get_by_role('button', name='Close inventory reset', exact=True)).to_be_disabled()
    page.keyboard.press('Escape')
    expect(page.get_by_test_id('stock-reset-modal')).to_be_visible()
    assert len(held) == 1
    first_body = held[0].request.post_data_json
    assert held[0].fetch().status == 200
    held[0].abort()
    retry = page.get_by_role('button', name='Retry unchanged reset', exact=True)
    expect(retry).to_be_enabled()
    with page.expect_request('**/api/mobile/inventory/stock/reset') as retry_request:
        retry.click()
    assert retry_request.value.post_data_json == first_body
    expect(page.get_by_test_id('stock-reset-modal')).to_have_count(0)
    with i.connect() as db:
        assert db.execute("SELECT count(*) FROM inventory_stock_movements WHERE kind='reset'").fetchone()[0] == 1


def test_changed_stock_requires_a_new_preview(page, native_inventory):
    url, i = native_inventory
    setup_stock(i)
    post(i, observe_all(i, start(i)))
    confirm = open_reset(page, url)
    expect(confirm).to_be_enabled()
    post(i, observe_all(i, start(i), amount='9'))
    confirm.click()
    expect(page.get_by_text('Stock changed after this preview. Reload the reset preview and confirm again.', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Retry unchanged reset', exact=True)).to_have_count(0)
    page.get_by_role('button', name='Reload reset preview', exact=True).click()
    expect(confirm).to_be_enabled()
    confirm.click()
    expect(page.get_by_test_id('stock-reset-modal')).to_have_count(0)
    expect(page.get_by_role('button', name='View stock: White Quella. 0 kg', exact=True)).to_be_visible()


def test_store_change_closes_reset_confirmation(page, native_inventory):
    url, i = native_inventory
    product, _ = setup_stock(i)
    post(i, observe_all(i, start(i)))
    expect(open_reset(page, url)).to_be_enabled()
    page.evaluate('(id) => window.__inventoryTest.switchStore(id)', i.stores[1])
    expect(page.get_by_test_id('stock-reset-modal')).to_have_count(0)
    with i.connect() as db:
        assert str(db.execute('SELECT quantity FROM inventory_stock_balances WHERE store_id=%s AND product_id=%s',
                              (i.stores[0], product['id'])).fetchone()[0]) == '13.25'
