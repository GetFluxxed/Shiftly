"""Real native counting screens, service permissions and durable PostgreSQL data."""
import os
from pathlib import Path
from playwright.sync_api import expect

from tests.inventory_services.test_counts import back_line
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory
from tests.inventory_services.test_counts import setup_stock, fields, start, observe_all, post


def screenshot(page, name):
    if os.environ.get('INVENTORY_SCREENSHOT_DIR'):
        page.screenshot(path=str(Path(os.environ['INVENTORY_SCREENSHOT_DIR'])/name),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')


def _same_node(first, second):
    return first.evaluate('(node, current) => node.isSameNode(current)', second)


def test_count_entry_keeps_dirty_editor_mounted_through_sync_ack_and_reopen(page, native_inventory):
    url, i = native_inventory
    setup_stock(i)
    count = start(i)
    line = back_line(i, count['id'])
    page.set_viewport_size({'width': 390, 'height': 844})
    held = []
    page.route('**/api/mobile/inventory/counts/*/lines/*', lambda route: held.append(route), times=1)
    page.goto(url + f'/counts/{count["id"]}/line/{line["id"]}')
    expect(page.get_by_label('Container count', exact=True)).to_be_visible()
    page.get_by_label('Container count', exact=True).fill('1')
    with page.expect_request(lambda request: request.method == 'POST' and '/api/mobile/inventory/counts/' in request.url and '/lines/' in request.url):
        page.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_test_id('count-entry-modal')).to_have_count(0)
    assert len(held) == 1
    page.get_by_role('button', name='All', exact=True).click()
    row = page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True)
    expect(row).to_be_visible()
    row.click()
    expect(page.get_by_label('Waiting to sync', exact=True)).to_be_visible()
    pending_modal = page.get_by_test_id('count-entry-modal').element_handle()
    assert pending_modal is not None
    page.get_by_label('Container count', exact=True).fill('2')

    held.pop().continue_()
    expect(page.get_by_role('button', name='All saved entries synced', exact=True)).to_be_visible()
    expect(page.get_by_label('Container count', exact=True)).to_have_value('2')
    acknowledged_modal = page.get_by_test_id('count-entry-modal').element_handle()
    assert acknowledged_modal is not None and _same_node(pending_modal, acknowledged_modal)

    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Close count entry', exact=True).click()
    expect(row).to_be_visible()
    row.click()
    expect(page.get_by_label('Container count', exact=True)).to_have_value('1')
    reopened_modal = page.get_by_test_id('count-entry-modal').element_handle()
    assert reopened_modal is not None and not _same_node(acknowledged_modal, reopened_modal)
    with i.connect() as db:
        assert db.execute("SELECT version,quantity FROM inventory_count_lines WHERE area='back'").fetchone() == (2, 6)


def test_native_count_resume_partial_review_post_history(page,native_inventory):
    url,i=native_inventory;product,_=setup_stock(i)
    post(i,observe_all(i,start(i),amount='18'))
    page.set_viewport_size({'width':390,'height':844});page.goto(url)
    page.get_by_role('button',name='View current inventory',exact=True).click()
    expect(page.get_by_role('button',name='View stock: White Quella. 18 kg',exact=True).get_by_text('18',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='View stock: White Quella. 18 kg',exact=True).get_by_text('kg',exact=True)).to_be_visible()
    expect(page.get_by_text('SKU 000184',exact=False)).to_have_count(0)
    page.get_by_role('button',name='Count inventory',exact=True).click()
    page.get_by_role('button',name='Back to current inventory',exact=True).click()
    expect(page.get_by_role('button',name='View stock: White Quella. 18 kg',exact=True).get_by_text('18',exact=True)).to_be_visible()
    page.get_by_role('button',name='Count inventory',exact=True).click()
    page.get_by_label('Count date (YYYY-MM-DD)',exact=True).fill('2026-09-25')
    page.get_by_role('button',name='Start store count',exact=True).click()
    expect(page.get_by_role('button',name='Not counted',exact=True)).to_be_visible()
    expect(page.get_by_text('1 product incomplete',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Front partials',exact=True)).to_have_count(0)
    review = page.get_by_role('button',name='Review count',exact=True)
    expect(review).to_contain_text('Review')
    review.click()
    expect(page.get_by_role('button',name='Submit for review',exact=True)).to_be_disabled()
    page.get_by_role('button',name='Back to count entries',exact=True).click()
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    page.get_by_role('textbox',name='Container amount 1',exact=True).fill('2')
    page.get_by_role('textbox',name='KG amount 1',exact=True).fill('1.25')
    expect(page.get_by_text('13.25 kg',exact=True)).to_be_visible()
    screenshot(page,'count-entry-phone.png')
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_text('All products counted',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Continue to front partials',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True)).to_have_count(0)
    page.get_by_role('button',name='All',exact=True).click()
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).get_by_text('13.25 kg',exact=True)).to_be_visible()
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity']=='18'
    page.get_by_role('button',name='Back to count inventory',exact=True).click()
    page.get_by_role('button',name='Back to current inventory',exact=True).click()
    expect(page.get_by_role('button',name='View stock: White Quella. 18 kg',exact=True).get_by_text('18',exact=True)).to_be_visible()
    page.get_by_role('button',name='Count inventory',exact=True).click()
    page.get_by_role('button',name='Resume count',exact=True).click()
    page.get_by_role('button',name='All',exact=True).click()
    page.get_by_role('button',name='Review count',exact=True).click()
    expect(page.get_by_role('button',name='Back to count entries',exact=True)).to_be_visible()
    expect(page.get_by_text('SKU 000184',exact=False)).to_have_count(0)
    page.evaluate('window.__workspaceTest.flush()')
    page.reload()
    page.get_by_role('button',name='Back to count entries',exact=True).click()
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).get_by_text('13.25 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Review count',exact=True).click()
    expect(page.get_by_text('13.25 kg',exact=True)).to_be_visible()
    expect(page.get_by_text('Previous: 18 kg',exact=True)).to_be_visible()
    expect(page.get_by_text('Change: -4.75 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Submit for review',exact=True).click()
    expect(page.get_by_role('button',name='Finalize inventory count',exact=True)).to_be_visible()
    screenshot(page,'count-review-phone.png')
    page.once('dialog',lambda dialog:dialog.accept())
    page.get_by_role('button',name='Finalize inventory count',exact=True).click()
    expect(page.get_by_text('Count finalized. Current inventory now shows these totals.',exact=True)).to_be_visible()
    page.get_by_role('button',name='View current inventory',exact=True).click()
    expect(page.get_by_role('button',name='View stock: White Quella. 13.25 kg',exact=True).get_by_text('13.25',exact=True)).to_be_visible()
    screenshot(page,'current-inventory-phone.png')
    page.get_by_role('button',name='View stock: White Quella. 13.25 kg',exact=True).click()
    expect(page.get_by_text('2 × Container [6 kg] + 0 kg loose + Measured total: 1.25 kg',exact=True)).to_be_visible()
    page.get_by_role('button',name='Back to current inventory',exact=True).click()
    page.get_by_role('button',name='Count history',exact=True).click()
    expect(page.get_by_role('button',name='Open count 2026-09-25',exact=True)).to_have_count(2)
    expect(page.get_by_role('button',name='Back to current inventory',exact=True)).to_be_visible()
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity']=='13.25'


def test_native_crew_saves_zero_but_cannot_finalize(page,native_inventory):
    url,i=native_inventory;setup_stock(i)
    with i.connect() as db:db.execute("UPDATE account_store_memberships SET capabilities=ARRAY['inventory.view','counts.submit'] WHERE user_id=%s",(i.users['crew'],))
    page.set_viewport_size({'width':1024,'height':900});page.goto(url+'/?crew')
    page.get_by_role('button',name='Begin Count',exact=True).click()
    page.get_by_role('button',name='Start store count',exact=True).click()
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    page.get_by_role('button',name='Set count to zero',exact=True).click()
    page.get_by_role('button',name='Save',exact=True).click()
    page.get_by_role('button',name='All',exact=True).click()
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).get_by_text('0 kg',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Front partials',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Review count',exact=True).click()
    page.get_by_role('button',name='Submit for review',exact=True).click()
    expect(page.get_by_text('An account with count-approval permission must finalize this count.',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Finalize inventory count',exact=True)).to_have_count(0)
    screenshot(page,'count-review-tablet.png')
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity'] is None
    page.evaluate('window.__inventoryTest.lock()')
    expect(page.get_by_text('Workspace locked',exact=True)).to_be_visible()
    expect(page.get_by_text('White Quella',exact=True)).to_have_count(0)


def test_native_uncertain_save_can_recover_without_duplicate_observation(page,native_inventory):
    url,i=native_inventory;setup_stock(i);page.goto(url)
    page.get_by_role('button',name='Begin Count',exact=True).click()
    page.get_by_role('button',name='Start store count',exact=True).click()
    page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).click()
    page.get_by_role('textbox',name='Container amount 1',exact=True).fill('1')
    def lose_response(route):
        if route.request.method=='POST':
            response=route.fetch()
            assert response.status==200
            route.abort()
        else:route.continue_()
    page.route('**/api/mobile/inventory/counts/*/lines/*',lose_response,times=1)
    page.get_by_role('button',name='Save',exact=True).click()
    expect(page.get_by_test_id('count-entry-modal')).to_have_count(0)
    page.get_by_role('button',name='Counts waiting to sync',exact=True).click()
    expect(page.get_by_text('Your entries are saved on this device. Keep Shiftly open with a connection to sync them before review.',exact=True)).to_be_visible()
    page.get_by_role('button',name='Sync now',exact=True).click()
    expect(page.get_by_role('button',name='Close saved counts',exact=True)).to_be_visible()
    page.get_by_role('button',name='Close saved counts',exact=True).click()
    expect(page.get_by_role('button',name='All saved entries synced',exact=True)).to_be_visible()
    page.get_by_role('button',name='All',exact=True).click()
    expect(page.get_by_role('button',name='Count White Quella · Shelf 1',exact=True).get_by_text('6 kg',exact=True)).to_be_visible()
    with i.connect() as db:
        assert db.execute("SELECT version,quantity FROM inventory_count_lines WHERE area='single'").fetchone()==(2,6)


def test_two_pass_count_keeps_measurements_independent_and_requires_front_coverage(page, native_inventory):
    url, i = native_inventory
    item, _ = setup_stock(i)
    empty = i.service.create_product(i.tokens['owner'], fields(
        i, name='Empty cocoa', sku='TWO-PASS-EMPTY', baseUnit='kg'))
    count = start(i)
    page.set_viewport_size({'width': 390, 'height': 844})
    page.goto(url + f'/counts/{count["id"]}')
    page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True).click()
    page.get_by_label('Container count', exact=True).fill('2')
    page.get_by_role('button', name='Add loose or partial', exact=True).click()
    page.get_by_label('Loose or partial', exact=True).fill('1250')
    page.get_by_role('radio', name='Grams', exact=True).click()
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True)).to_have_count(0)
    expect(page.get_by_role('button', name='Continue to front partials', exact=True)).to_be_disabled()
    page.get_by_role('button', name='Count Empty cocoa · Unassigned', exact=True).click()
    page.get_by_role('button', name='Set count to zero', exact=True).click()
    page.get_by_role('button', name='Save', exact=True).click()
    page.get_by_role('button', name='All', exact=True).click()
    screenshot(page, 'count-two-pass-back.png')
    page.get_by_role('button', name='Continue to front partials', exact=True).click()

    expect(page.get_by_role('button', name='Count White Quella · Front', exact=True)).to_be_visible()
    page.get_by_role('button', name='Review count', exact=True).click()
    expect(page.get_by_role('button', name='Submit for review', exact=True)).to_be_disabled()
    expect(page.get_by_text('Back: 13.25 kg + Front: Not complete', exact=True)).to_be_visible()
    expect(page.get_by_text('Not complete', exact=True)).to_have_count(2)
    page.get_by_role('button', name='Back to count entries', exact=True).click()
    page.get_by_role('button', name='Count White Quella · Front', exact=True).click()
    expect(page.get_by_role('textbox', name='Measured total', exact=True)).to_have_value('')
    expect(page.get_by_role('button', name='Save', exact=True)).to_be_disabled()
    page.get_by_role('textbox', name='Measured total', exact=True).fill('750')
    page.get_by_role('radio', name='Grams', exact=True).click()
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_role('button', name='All saved entries synced', exact=True)).to_be_visible()

    page.get_by_role('button', name='Back stock', exact=True).click()
    page.get_by_role('button', name='All', exact=True).click()
    page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True).click()
    expect(page.get_by_label('Container count', exact=True)).to_have_value('2')
    expect(page.get_by_label('Loose or partial', exact=True)).to_have_value('1250')
    page.get_by_label('Container count', exact=True).fill('1')
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_role('button', name='All saved entries synced', exact=True)).to_be_visible()
    page.get_by_role('button', name='Front partials', exact=True).click()
    page.evaluate('window.__workspaceTest.flush()')
    page.reload()
    front_row = page.get_by_role('button', name='Count White Quella · Front', exact=True)
    expect(front_row.get_by_text('0.75 kg', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True)).to_have_count(0)
    screenshot(page, 'count-two-pass-front.png')
    front_row.click()
    expect(page.get_by_role('textbox', name='Measured total', exact=True)).to_have_value('750')
    expect(page.get_by_label('Container count', exact=True)).to_have_count(0)
    screenshot(page, 'count-two-pass-front-entry.png')
    page.get_by_role('button', name='Close count entry', exact=True).click()

    page.get_by_role('button', name='Review count', exact=True).click()
    expect(page.get_by_role('button', name='Submit for review', exact=True)).to_be_disabled()
    expect(page.get_by_text('Back: 7.25 kg + Front: 0.75 kg', exact=True)).to_be_visible()
    expect(page.get_by_text('8 kg', exact=True)).to_be_visible()
    page.get_by_role('button', name='Back to count entries', exact=True).click()
    page.get_by_role('button', name='Count Empty cocoa · Front', exact=True).click()
    expect(page.get_by_role('button', name='Save', exact=True)).to_be_disabled()
    page.get_by_role('button', name='Set count to zero', exact=True).click()
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_role('button', name='All saved entries synced', exact=True)).to_be_visible()
    expect(page.get_by_text('All products counted', exact=True)).to_be_visible()
    for width in (320, 768):
        page.set_viewport_size({'width': width, 'height': 900})
        screenshot(page, f'count-two-pass-{width}.png')
    page.get_by_role('button', name='Review count', exact=True).click()
    expect(page.get_by_role('button', name='Submit for review', exact=True)).to_be_enabled()
    screenshot(page, 'count-two-pass-review.png')
    page.get_by_role('button', name='Submit for review', exact=True).click()
    expect(page.get_by_role('button', name='Finalize inventory count', exact=True)).to_be_visible()
    totals = {row['productId']: row for row in i.counts.comparisons(i.tokens['owner'], count['id'])['items']}
    assert (totals[item['id']]['backQuantity'], totals[item['id']]['frontQuantity'], totals[item['id']]['quantity']) == ('7.25','0.75','8')
    assert totals[empty['id']]['quantity'] == '0'
    assert all(row['quantity'] is None for row in i.counts.stock(i.tokens['owner'])['items'])


def test_legacy_draft_sync_preserves_evidence_when_resuming_adopted_two_pass_count(page, native_inventory):
    from tests.inventory_services.test_two_pass_counts import legacy_count

    url, i = native_inventory
    setup_stock(i)
    count = legacy_count(i)
    page.goto(url + f'/counts/{count["id"]}')
    expect(page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Use back stock + front partials', exact=True)).to_have_count(0)
    page.route('**/api/mobile/**', lambda route: route.abort())
    page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True).click()
    page.get_by_role('textbox', name='Container amount 1', exact=True).fill('1')
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_role('button', name='Counts waiting to sync', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Use back stock + front partials', exact=True)).to_have_count(0)

    page.unroute('**/api/mobile/**')
    page.get_by_role('button', name='Reconnect to Shiftly', exact=True).click()
    expect(page.get_by_role('button', name='Back to count inventory', exact=True)).to_be_visible()
    page.get_by_role('button', name='Counts waiting to sync', exact=True).click()
    page.get_by_role('button', name='Sync now', exact=True).click()
    expect(page.get_by_text('Every saved entry has reached Shiftly.', exact=True)).to_be_visible()
    page.get_by_role('button', name='Close saved counts', exact=True).click()
    expect(page.get_by_role('button', name='All saved entries synced', exact=True)).to_be_visible()
    before = back_line(i,count['id'])
    assert before['quantity'] == '6' and before['area'] == 'single'
    expect(page.get_by_role('button', name='Use back stock + front partials', exact=True)).to_have_count(0)
    current = i.counts.detail(i.tokens['owner'],count['id'])
    i.counts.enable_two_pass(i.tokens['owner'],count['id'],fields(
        i,version=current['version'],existingAmounts='back_stock_only'))
    page.reload()
    expect(page.get_by_role('button', name='Back stock', exact=True)).to_be_visible()
    page.get_by_role('button', name='All', exact=True).click()
    expect(page.get_by_role('button', name='Count White Quella · Shelf 1', exact=True).get_by_text('6 kg', exact=True)).to_be_visible()
    after = back_line(i,count['id'])
    assert after == {**before,'area':'back'}
    page.get_by_role('button', name='Continue to front partials', exact=True).click()
    expect(page.get_by_role('button', name='Count White Quella · Front', exact=True).get_by_text('Not counted', exact=True)).to_be_visible()
    page.get_by_role('button', name='Review count', exact=True).click()
    expect(page.get_by_role('button', name='Submit for review', exact=True)).to_be_disabled()
    assert i.counts.stock(i.tokens['owner'])['items'][0]['quantity'] is None
