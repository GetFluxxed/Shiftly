"""Count review live search resets pages and preserves its own remembered query."""
import os
from pathlib import Path

from playwright.sync_api import expect

from tests.inventory_services.test_counts import fields
from tests.inventory_services.test_rendered_native import inventory_bundle, native_inventory


def assert_review_phone_layout(page, width):
    page.set_viewport_size({'width':width,'height':844})
    back = page.get_by_role('button',name='Back to count entries',exact=True)
    options = page.get_by_role('button',name='Count options',exact=True)
    submit = page.get_by_role('button',name='Submit for review',exact=True)
    back.scroll_into_view_if_needed()
    for control in (back,options,submit):
        expect(control).to_be_in_viewport()
    left, middle, right = [control.bounding_box() for control in (back,options,submit)]
    assert left and middle and right
    assert left['x'] < width/2 < right['x']
    assert left['x']+left['width'] <= middle['x']
    assert middle['x']+middle['width'] <= right['x']
    assert max(box['y'] for box in (left,middle,right))-min(box['y'] for box in (left,middle,right)) <= 2
    assert all(box['height'] >= 44 and box['x'] >= 0 and box['x']+box['width'] <= width for box in (left,middle,right))
    title = page.get_by_role('heading',name='Review count',exact=True).bounding_box()
    assert title and max(box['y']+box['height'] for box in (left,middle,right)) <= title['y']
    expect(submit).to_have_text('Submit')
    for removed in ('Changes since previous count','Stock changes do not measure ingredient usage','Count every product'):
        expect(page.get_by_text(removed,exact=False)).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if directory := os.environ.get('INVENTORY_SCREENSHOT_DIR'):
        Path(directory).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(directory)/f'count-review-toolbar-{width}.png'),full_page=False,animations='disabled')


def test_review_live_search_clears_pagination_and_survives_return_and_reload(page, native_inventory):
    url, inventory = native_inventory
    for index in range(1,43):
        inventory.service.create_product(inventory.tokens['owner'],fields(
            inventory,name=f'Cocoa {index:02}',sku=f'{index:06}',baseUnit='each'))
    inventory.service.create_product(inventory.tokens['owner'],fields(
        inventory,name='Vanilla concentrate',sku='VANILLA',baseUnit='each'))
    count = inventory.counts.start(inventory.tokens['owner'],fields(inventory,businessDate='2026-09-25'))
    assert count['workflow']=='single'
    page.set_viewport_size({'width':390,'height':844})
    page.goto(url)
    page.get_by_role('button',name='Begin Count',exact=True).click()
    page.get_by_role('button',name='Resume count',exact=True).click()
    search = page.get_by_role('textbox',name='Find a product',exact=True)

    # Both screens share the compact control; typing alone filters the count.
    search.fill('cOcOa 02')
    expect(page.get_by_role('button',name='Count Cocoa 02 · Unassigned',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Count Cocoa 01 · Unassigned',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Clear product search',exact=True).click()
    expect(search).to_have_value('')
    expect(page.get_by_role('button',name='Count Cocoa 01 · Unassigned',exact=True)).to_be_visible()
    page.get_by_role('button',name='Review count',exact=True).click()
    expect(page.get_by_role('button',name='Submit for review',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Search inventory',exact=True)).to_have_count(0)
    expect(page.get_by_text('Cocoa 01',exact=True)).to_be_visible()
    for width in (320,390):
        assert_review_phone_layout(page,width)

    # A new query must reach an earlier alphabetical page without an extra tap.
    page.get_by_role('button',name='Next page',exact=True).click()
    expect(page.get_by_text('Vanilla concentrate',exact=True)).to_be_visible()
    expect(page.get_by_text('Cocoa 01',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Back to first page',exact=True)).to_be_visible()
    page.evaluate('window.__workspaceTest.flush()')
    page.reload()
    expect(page.get_by_text('Vanilla concentrate',exact=True)).to_be_visible()
    # Let the search delay elapse: unchanged restored input must keep its page.
    page.wait_for_timeout(400)
    expect(page.get_by_text('Vanilla concentrate',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Back to first page',exact=True)).to_be_visible()
    search.fill('cOcOa 01')
    expect(page.get_by_text('Cocoa 01',exact=True)).to_be_visible()
    expect(page.get_by_text('Vanilla concentrate',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Back to first page',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Next page',exact=True)).to_have_count(0)

    page.get_by_role('button',name='Clear product search',exact=True).click()
    expect(search).to_have_value('')
    expect(page.get_by_text('Cocoa 01',exact=True)).to_be_visible()
    expect(page.get_by_text('Cocoa 02',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Next page',exact=True)).to_be_visible()
    expect(page.get_by_text('Vanilla concentrate',exact=True)).to_have_count(0)

    # SKU matching keeps leading zeros and updates without keyboard submission.
    search.fill('000017')
    expect(page.get_by_text('Cocoa 17',exact=True)).to_be_visible()
    expect(page.get_by_text('Cocoa 01',exact=True)).to_have_count(0)
    expect(page.get_by_text('Cocoa 18',exact=True)).to_have_count(0)
    expect(page.get_by_text('Not complete',exact=True)).to_be_visible()
    expect(page.get_by_text('Previous: No previous count',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Next page',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Back to count entries',exact=True).click()
    expect(search).to_have_value('')
    expect(page.get_by_role('button',name='Count Cocoa 01 · Unassigned',exact=True)).to_be_visible()
    page.get_by_role('button',name='Review count',exact=True).click()
    expect(search).to_have_value('000017')
    expect(page.get_by_text('Cocoa 17',exact=True)).to_be_visible()
    expect(page.get_by_text('Cocoa 01',exact=True)).to_have_count(0)

    page.evaluate('window.__workspaceTest.flush()')
    page.reload()
    expect(search).to_have_value('000017')
    expect(page.get_by_text('Cocoa 17',exact=True)).to_be_visible()
    expect(page.get_by_text('Cocoa 01',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Submit for review',exact=True)).to_be_disabled()
    page.set_viewport_size({'width':320,'height':844})
    search.scroll_into_view_if_needed()
    expect(page.get_by_role('button',name='Clear product search',exact=True)).to_be_in_viewport()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    search_bounds = search.bounding_box()
    assert search_bounds and search_bounds['x'] >= 0 and search_bounds['x'] + search_bounds['width'] <= 320
    if directory := os.environ.get('INVENTORY_SCREENSHOT_DIR'):
        Path(directory).mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(Path(directory)/'count-review-live-search-320.png'),full_page=False,animations='disabled')
    current = inventory.counts.detail(inventory.tokens['owner'],count['id'])
    assert current['state']=='draft' and current['countedLines']==0
    assert current['version']==count['version']
