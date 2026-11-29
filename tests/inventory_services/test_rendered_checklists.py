"""Personal daily walkthroughs through real native screen modules and Expo routes."""
import re
import json
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect
from tests.inventory_services.test_rendered_full_navigation import full_router_bundle, full_router_url
from tests.inventory_services.test_rendered_reports_compact import open_fresh, assert_no_horizontal_overflow

EXTERIOR = 'Exterior is clean, including walkways and benches.'


def test_today_checklists_complete_undo_and_reopen(page: Page, full_router_url: str):
    page.set_viewport_size({'width': 390, 'height': 844})
    open_fresh(page, f'{full_router_url}/today?role=owner')
    expect(page.get_by_role('button', name='Account', exact=True)).to_have_count(0)
    expect(page.get_by_role('tab', name='Account', exact=True)).to_be_visible()
    page.get_by_role('button', name='Checklists', exact=True).click()
    expect(page).to_have_url(re.compile(r'/checklists(?:\?.*)?$'))
    checkbox = page.get_by_role('checkbox', name=EXTERIOR, exact=True)
    expect(checkbox).not_to_be_checked()
    checkbox.click()
    expect(checkbox).to_be_checked()
    expect(page.get_by_text('1 of 31 complete', exact=True)).to_be_visible()
    expect(page.get_by_text('Saved', exact=True)).to_be_visible()
    assert checkbox.evaluate('el => getComputedStyle(el).backgroundColor') == 'rgb(242, 231, 216)'
    page.reload()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).to_be_checked()
    page.get_by_role('checkbox', name=EXTERIOR, exact=True).click()
    expect(page.get_by_text('0 of 31 complete', exact=True)).to_be_visible()
    page.get_by_role('button', name='Back to Today', exact=True).click()
    expect(page).to_have_url(re.compile(r'/today(?:\?.*)?$'))
    page.get_by_role('button', name='Checklists', exact=True).click()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).not_to_be_checked()
    assert_no_horizontal_overflow(page)


def test_checklist_notes_and_tastings_save(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=owner')
    expect(page.get_by_role('radio', name='Opening', exact=True)).to_be_checked()
    expect(page.get_by_role('button', name='Edit shift', exact=True)).to_have_count(0)
    sheet = page.get_by_test_id('checklist-editor')
    page.get_by_role('button', name='Follow-up & accountability', exact=True).click()
    page.get_by_role('button', name='Follow-up notes', exact=True).click()
    sheet.get_by_label('Outstanding items for next manager', exact=True).fill('Check the freezer seal.')
    sheet.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_text('Check the freezer seal.', exact=True)).to_be_visible()
    page.get_by_role('button', name='Gelato quality', exact=True).click()
    page.get_by_role('button', name='Tasting log', exact=True).click()
    sheet.get_by_label('Flavor 1', exact=True).fill('Pistacchio')
    sheet.get_by_label('Consistency 1', exact=True).fill('Smooth')
    sheet.get_by_label('Flavor / quality notes 1', exact=True).fill('Balanced')
    sheet.get_by_role('button', name='Save', exact=True).click()
    expect(page.get_by_text('Pistacchio', exact=True)).to_be_visible()
    page.reload()
    page.get_by_role('button', name='Gelato quality', exact=True).click()
    expect(page.get_by_text('Smooth · Balanced', exact=True)).to_be_visible()
    # Owner cannot see the same store's manager record.
    page.goto(f'{full_router_url}/checklists?role=manager')
    expect(page.get_by_text('Not started', exact=True)).to_be_visible()
    expect(page.get_by_text('Check the freezer seal.', exact=True)).to_have_count(0)


def test_checklist_uncertain_write_retry_and_conflict(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=manager&checklist-save=uncertain')
    checkbox = page.get_by_role('checkbox', name=EXTERIOR, exact=True)
    checkbox.click()
    expect(page.get_by_text('Save not confirmed.', exact=False)).to_be_visible()
    expect(checkbox).to_be_checked()
    expect(checkbox).to_be_disabled()
    expect(page.get_by_role('radio', name='Midday', exact=True)).to_be_disabled()
    page.get_by_role('button', name='Retry save', exact=True).click()
    expect(page.get_by_text('Saved', exact=True)).to_be_visible()
    ids = page.evaluate("window.__checklistRequests.filter(r => r.method === 'POST').map(r => r.requestId)")
    assert len(ids) == 2 and ids[0] == ids[1]
    expect(checkbox).to_be_enabled()

    open_fresh(page, f'{full_router_url}/checklists?role=manager&checklist-save=conflict')
    page.get_by_role('checkbox', name=EXTERIOR, exact=True).click()
    expect(page.get_by_text('Your checklist changed on another device.', exact=False)).to_be_visible()
    page.get_by_role('button', name='Reload latest', exact=True).click()
    expect(page.get_by_role('checkbox', name='Glass is clean.', exact=True)).to_be_checked()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).not_to_be_checked()


def test_checklist_pending_blocks_duplicate_taps(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=manager&checklist-save=pending')
    checkbox = page.get_by_role('checkbox', name=EXTERIOR, exact=True)
    checkbox.click()
    expect(checkbox).to_be_disabled()
    expect(page.get_by_role('button', name='Refresh checklist', exact=True)).to_be_disabled()
    expect(page.get_by_role('radio', name='Midday', exact=True)).to_be_disabled()
    assert page.evaluate("window.__checklistRequests.filter(r => r.method === 'POST').length") == 1
    page.evaluate('window.__checklistRelease()')
    expect(checkbox).to_be_enabled()
    expect(checkbox).to_be_checked()
    expect(page.get_by_role('radio', name='Midday', exact=True)).to_be_enabled()


@pytest.mark.parametrize('role', ['crew', 'production', 'admin'])
def test_checklist_not_offered_to_other_roles(page: Page, full_router_url: str, role: str):
    open_fresh(page, f'{full_router_url}/today?role={role}')
    expect(page.get_by_role('button', name='Checklists', exact=True)).to_have_count(0)
    expect(page.get_by_role('tab', name='Account', exact=True)).to_be_visible()
    page.goto(f'{full_router_url}/checklists?role={role}')
    expect(page).to_have_url(re.compile(r'/today(?:\?.*)?$'))
    assert page.evaluate('window.__checklistRequests.length') == 0


def test_checklist_phone_tablet_layout(page: Page, full_router_url: str, tmp_path: Path):
    open_fresh(page, f'{full_router_url}/checklists?role=manager')
    for width in (320, 390, 768, 1024):
        page.set_viewport_size({'width': width, 'height': 900})
        expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).to_be_visible()
        assert_no_horizontal_overflow(page)
    page.set_viewport_size({'width': 390, 'height': 844})
    page.get_by_role('checkbox', name=EXTERIOR, exact=True).click()
    expect(page.get_by_text('Saved', exact=True)).to_be_visible()
    page.screenshot(path=str(tmp_path / 'checklist-phone.png'), full_page=True)
    page.set_viewport_size({'width': 1024, 'height': 900})
    page.screenshot(path=str(tmp_path / 'checklist-tablet.png'), full_page=True)


def test_old_notes_draft_does_not_overwrite_newer_server_version(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=owner')
    page.get_by_role('button', name='Follow-up & accountability', exact=True).click()
    page.get_by_role('button', name='Follow-up notes', exact=True).click()
    sheet = page.get_by_test_id('checklist-editor')
    sheet.get_by_label('Outstanding items for next manager', exact=True).fill('Old device draft')
    # Another device saves this account's daily checklist while this sheet is open.
    page.evaluate("""() => {
      const d = new Date();
      const date = [d.getFullYear(), d.getMonth()+1, d.getDate()].map((v,i) => String(v).padStart(i ? 2 : 4,'0')).join('-');
      const key = `checklist.fixture:owner:1:${date}:opening`;
      // Seed a committed record by copying the data fetched by the screen.
      window.__checklistExternalDate = date;
    }""")
    sheet.get_by_role('button', name='Save', exact=True).click()
    expect(sheet).to_have_count(0)
    page.get_by_role('button', name='Follow-up notes', exact=True).click()
    sheet.get_by_label('Outstanding items for next manager', exact=True).fill('Unsaved old text')
    page.evaluate("""() => {
      const key = `checklist.fixture:owner:1:${window.__checklistExternalDate}:opening`;
      const record = JSON.parse(sessionStorage.getItem(key));
      record.version += 1; record.notes.handoff = 'Newer saved handoff';
      sessionStorage.setItem(key, JSON.stringify(record));
    }""")
    page.reload()
    expect(page.get_by_test_id('checklist-editor')).to_have_count(0)
    page.get_by_role('button', name='Follow-up & accountability', exact=True).click()
    expect(page.get_by_text('Newer saved handoff', exact=True)).to_be_visible()


def test_checklist_rolls_to_fresh_local_day(page: Page, full_router_url: str):
    page.clock.install(time=__import__('datetime').datetime(2026, 11, 28, 23, 59, 50))
    open_fresh(page, f'{full_router_url}/checklists?role=owner')
    page.get_by_role('checkbox', name=EXTERIOR, exact=True).click()
    expect(page.get_by_text('1 of 31 complete', exact=True)).to_be_visible()
    expect(page.get_by_text('Saved', exact=True)).to_be_visible()
    page.clock.fast_forward(31000)
    expect(page.get_by_text('0 of 31 complete', exact=True)).to_be_visible()
    expect(page.get_by_text('Sunday, November 29', exact=True)).to_be_visible()


def test_completing_later_section_preserves_open_section_and_scroll(page: Page, full_router_url: str):
    page.set_viewport_size({'width': 390, 'height': 844})
    open_fresh(page, f'{full_router_url}/checklists?role=manager')
    page.get_by_role('button', name='Manager tasks', exact=True).click()
    row = page.get_by_role('checkbox', name='Print the line chart for the day and lay out breaks.', exact=True)
    row.scroll_into_view_if_needed()
    scroll = page.get_by_test_id('workspace-scroll')
    before = scroll.evaluate('el => el.scrollTop')
    reads_before = page.evaluate("window.__checklistRequests.filter(r => r.method === 'GET').length")
    row.click()
    expect(row).to_be_checked()
    expect(row).to_be_enabled()
    expect(page.get_by_role('button', name='Manager tasks', exact=True)).to_have_attribute('aria-expanded', 'true')
    expect(page.get_by_role('alert')).to_have_count(0)
    assert scroll.evaluate('el => el.scrollTop') == before
    assert page.evaluate("window.__checklistRequests.filter(r => r.method === 'GET').length") == reads_before
    row.click()
    expect(row).not_to_be_checked()
    expect(row).to_be_enabled()
    assert scroll.evaluate('el => el.scrollTop') == before


TEMPLATE = json.loads((Path(__file__).resolve().parents[2] / 'backend/shiftly/checklists/template.json').read_text())


def check_every_item(page: Page):
    for section in TEMPLATE['sections']:
        if not section['items']:
            continue
        header = page.get_by_role('button', name=section['title'], exact=True)
        if header.get_attribute('aria-expanded') != 'true':
            header.click()
        for item in section['items']:
            row = page.get_by_role('checkbox', name=item['label'], exact=True)
            if not row.is_checked():
                row.click()
                expect(row).to_be_checked()
                expect(row).to_be_enabled()
    expect(page.get_by_text('31 of 31 complete', exact=True)).to_be_visible()


def fill_note(page: Page, section: str, button: str, label: str, value: str):
    header = page.get_by_role('button', name=section, exact=True)
    if header.get_attribute('aria-expanded') != 'true':
        header.click()
    page.get_by_role('button', name=button, exact=True).click()
    sheet = page.get_by_test_id('checklist-editor')
    sheet.get_by_label(label, exact=True).fill(value)
    sheet.get_by_role('button', name='Save', exact=True).click()
    expect(sheet).to_have_count(0)


def test_finish_checklist_and_inspect_completed_report_as_other_manager(page: Page, full_router_url: str, tmp_path: Path):
    page.set_viewport_size({'width': 390, 'height': 844})
    open_fresh(page, f'{full_router_url}/checklists?role=manager')
    expect(page.get_by_role('button', name='Complete checklist', exact=True)).to_be_disabled()
    first = page.get_by_role('checkbox', name=EXTERIOR, exact=True)
    first.click()
    expect(first).to_be_checked()
    expect(first).to_be_enabled()
    # Checking a task should never hide the section's note editor.
    expect(page.get_by_role('button', name='Notes', exact=True)).to_be_enabled()
    fill_note(page, 'Store walkthrough', 'Notes', 'Immediate attention / follow-up items', 'Inspect the front bench.')
    fill_note(page, 'Follow-up & accountability', 'Follow-up notes', 'Outstanding items for next manager', 'Check the freezer seal.')
    fill_note(page, 'Gelato quality', 'Tasting log', 'Flavor 1', 'Pistacchio')
    fill_note(page, 'Gelato quality', 'Tasting log', 'Consistency 1', 'Smooth')
    fill_note(page, 'Gelato quality', 'Tasting log', 'Flavor / quality notes 1', 'Balanced')
    # A saved draft does not enter the report inbox.
    page.get_by_role('tab', name='Reports', exact=True).click()
    page.get_by_role('radio', name='Checklist reports', exact=True).click()
    expect(page.get_by_role('heading', name='No checklist reports', exact=True)).to_be_visible()
    page.get_by_role('tab', name='Today', exact=True).click()
    page.get_by_role('button', name='Checklists', exact=True).click()
    check_every_item(page)
    # Even after every task is checked, notes remain editable until submission.
    fill_note(page, 'Store walkthrough', 'Notes', 'Immediate attention / follow-up items', 'Clean the front bench.')
    expect(page.get_by_text('Clean the front bench.', exact=True)).to_be_visible()
    expect(page.get_by_text('31 of 31 complete', exact=True)).to_be_visible()
    page.get_by_role('button', name='Gelato quality', exact=True).click()
    expect(page.get_by_role('button', name='Tasting log', exact=True)).to_be_enabled()
    complete = page.get_by_role('button', name='Complete checklist', exact=True)
    expect(complete).to_be_enabled()
    complete.click()
    confirmation = page.get_by_test_id('checklist-completion')
    expect(confirmation).to_be_visible()
    confirmation.get_by_role('button', name='Cancel', exact=True).click()
    expect(complete).to_be_enabled()
    complete.click()
    confirmation.get_by_role('button', name='Confirm completion', exact=True).click()
    expect(confirmation).to_have_count(0)
    expect(page.get_by_text('Sent to Reports', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Complete checklist', exact=True)).to_have_count(0)
    expect(page.get_by_role('button', name='Edit shift', exact=True)).to_have_count(0)
    # Keep the last expanded section on completion, then check readonly persisted state.
    expect(page.get_by_role('button', name='Gelato quality', exact=True)).to_have_attribute('aria-expanded', 'true')
    page.goto(f'{full_router_url}/checklists?role=manager')
    expect(page.get_by_text('Sent to Reports', exact=True)).to_be_visible()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).to_be_checked()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).to_be_disabled()
    expect(page.get_by_text('Clean the front bench.', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Notes', exact=True)).to_have_count(0)
    page.screenshot(path=str(tmp_path / 'checklist-completed-phone.png'))
    page.get_by_role('button', name='Uniform & appearance', exact=True).click()
    expect(page.get_by_role('button', name='Notes', exact=True)).to_have_count(0)
    page.get_by_role('button', name='Gelato quality', exact=True).click()
    expect(page.get_by_role('button', name='Tasting log', exact=True)).to_have_count(0)
    page.get_by_role('button', name='Follow-up & accountability', exact=True).click()
    expect(page.get_by_text('Check the freezer seal.', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='Follow-up notes', exact=True)).to_have_count(0)
    page.get_by_role('tab', name='Reports', exact=True).click()
    page.get_by_role('radio', name='Checklist reports', exact=True).click()
    expect(page.get_by_role('button', name=re.compile(r'Checklist report, .*Opening, 31 of 31 complete'))).to_have_count(1)
    # The same-store owner can read the manager's completion but not the manager's draft or private tab.
    page.goto(f'{full_router_url}/reports?role=owner')
    page.get_by_role('radio', name='Checklist reports', exact=True).click()
    row = page.get_by_role('button', name=re.compile(r'Checklist report, .*Opening, 31 of 31 complete'))
    expect(row).to_have_count(1)
    for width in (320, 390, 768, 1024):
        page.set_viewport_size({'width': width, 'height': 900})
        assert_no_horizontal_overflow(page)
    page.set_viewport_size({'width': 390, 'height': 844})
    page.screenshot(path=str(tmp_path / 'checklist-inbox-phone.png'))
    row.click()
    detail = page.get_by_test_id('checklist-report-modal')
    expect(detail.get_by_role('heading', name='Manager daily walkthrough', exact=True)).to_be_visible()
    expect(detail.get_by_text('Walkthrough: Opening', exact=True)).to_be_visible()
    page.wait_for_function("document.querySelector('[data-testid=checklist-report-modal]')?.getBoundingClientRect().y < 25")
    page.screenshot(path=str(tmp_path / 'checklist-detail-phone.png'))
    expect(detail.get_by_test_id('checklist-report-section-store').get_by_text('Clean the front bench.', exact=True)).to_be_visible()
    expect(detail.get_by_test_id('checklist-report-section-follow-up').get_by_text('Check the freezer seal.', exact=True)).to_be_visible()
    gelato = detail.get_by_test_id('checklist-report-section-gelato')
    expect(gelato.get_by_text('Flavor', exact=True)).to_be_visible()
    expect(gelato.get_by_text('Pistacchio', exact=True)).to_be_visible()
    expect(gelato.get_by_text('Smooth', exact=True)).to_be_visible()
    expect(gelato.get_by_text('Flavor / quality notes', exact=True)).to_be_visible()
    expect(gelato.get_by_text('Balanced', exact=True)).to_be_visible()
    gelato.get_by_text('Balanced', exact=True).scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'checklist-detail-notes-phone.png'))
    expect(detail.get_by_text('Uniform follow-up / items to correct', exact=True)).to_have_count(0)
    expect(detail.get_by_role('textbox')).to_have_count(0)
    page.set_viewport_size({'width': 320, 'height': 800})
    assert_no_horizontal_overflow(page)
    detail.get_by_role('button', name='Close checklist report', exact=True).click()
    expect(detail).to_have_count(0)


def test_uncertain_completion_reuses_request_and_inbox_has_single_report(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=manager&checklist-complete=uncertain')
    check_every_item(page)
    page.get_by_role('button', name='Complete checklist', exact=True).click()
    sheet = page.get_by_test_id('checklist-completion')
    sheet.get_by_role('button', name='Confirm completion', exact=True).click()
    expect(sheet.get_by_text('Completion not confirmed.', exact=False)).to_be_visible()
    expect(sheet.get_by_role('button', name='Cancel', exact=True)).to_be_disabled()
    expect(sheet.get_by_role('button', name='Close completion confirmation', exact=True)).to_be_disabled()
    sheet.get_by_role('button', name='Retry completion', exact=True).click()
    expect(page.get_by_text('Sent to Reports', exact=True)).to_be_visible()
    ids = page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/daily/complete').map(r => r.requestId)")
    assert len(ids) == 2 and ids[0] == ids[1]
    page.get_by_role('tab', name='Reports', exact=True).click()
    page.get_by_role('radio', name='Checklist reports', exact=True).click()
    expect(page.get_by_role('button', name=re.compile(r'Checklist report, .*31 of 31 complete'))).to_have_count(1)


@pytest.mark.parametrize('role', ['crew', 'production', 'admin'])
def test_checklist_report_inbox_hidden_from_non_manager_roles(page: Page, full_router_url: str, role: str):
    open_fresh(page, f'{full_router_url}/reports?role={role}')
    expect(page.get_by_role('radio', name='Shift reports', exact=True)).to_be_visible()
    expect(page.get_by_role('radio', name='Checklist reports', exact=True)).to_have_count(0)
    assert page.evaluate('window.__checklistRequests.length') == 0


def test_pending_completion_locks_confirmation_and_sends_once(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=owner&checklist-complete=pending')
    check_every_item(page)
    page.get_by_role('button', name='Complete checklist', exact=True).click()
    sheet = page.get_by_test_id('checklist-completion')
    sheet.get_by_role('button', name='Confirm completion', exact=True).click()
    expect(sheet.get_by_role('button', name='Confirm completion', exact=True)).to_have_count(0)
    expect(sheet.get_by_role('button', name='Cancel', exact=True)).to_be_disabled()
    expect(sheet.get_by_role('button', name='Close completion confirmation', exact=True)).to_be_disabled()
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/daily/complete').length") == 1
    page.evaluate('window.__checklistRelease()')
    expect(page.get_by_text('Sent to Reports', exact=True)).to_be_visible()
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/daily/complete').length") == 1


def finish_selected_walkthrough(page: Page):
    check_every_item(page)
    page.get_by_role('button', name='Complete checklist', exact=True).click()
    sheet = page.get_by_test_id('checklist-completion')
    expect(sheet).to_be_visible()
    expect(page.get_by_test_id('checklist-period-midday')).to_be_disabled()
    sheet.get_by_role('button', name='Confirm completion', exact=True).click()
    expect(sheet).to_have_count(0)
    expect(page.get_by_text('Sent to Reports', exact=True)).to_be_visible()


def choose_walkthrough(page: Page, label: str):
    choice = page.get_by_role('radio', name=label, exact=True)
    choice.click()
    expect(choice).to_be_checked()
    expect(page.get_by_role('heading', name=label if label == 'Earlier walkthrough' else f'{label} walkthrough', exact=True)).to_be_visible()


def test_three_independent_walkthroughs_and_grouped_reports(page: Page, full_router_url: str, tmp_path: Path):
    page.set_viewport_size({'width': 390, 'height': 844})
    open_fresh(page, f'{full_router_url}/checklists?role=manager')
    selector = page.get_by_role('radiogroup', name='Daily walkthrough', exact=True)
    expect(selector.get_by_role('radio')).to_have_count(3)
    expect(selector.get_by_role('radio', name='Opening', exact=True)).to_be_checked()
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/day').length") == 1
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/daily' && r.method === 'GET').map(r => r.walkthrough)") == ['opening']
    fill_note(page, 'Store walkthrough', 'Notes', 'Immediate attention / follow-up items', 'Opening: clean the benches.')
    finish_selected_walkthrough(page)
    expect(page.get_by_test_id('checklist-period-opening').get_by_text('Done', exact=True)).to_be_visible()
    expect(page.get_by_test_id('checklist-period-midday').get_by_text('0/31', exact=True)).to_be_visible()
    choose_walkthrough(page, 'Midday')
    expect(page.get_by_text('0 of 31 complete', exact=True)).to_be_visible()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).not_to_be_checked()
    expect(page.get_by_text('Opening: clean the benches.', exact=True)).to_have_count(0)
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/day').length") == 1
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/daily' && r.method === 'GET').map(r => r.walkthrough)") == ['opening', 'midday']
    page.get_by_test_id('workspace-scroll').evaluate('el => el.scrollTop = 0')
    page.screenshot(path=str(tmp_path / 'checklist-period-selector-phone.png'))
    fill_note(page, 'Store walkthrough', 'Notes', 'Immediate attention / follow-up items', 'Midday: check the display.')
    finish_selected_walkthrough(page)
    choose_walkthrough(page, 'Closing')
    expect(page.get_by_text('0 of 31 complete', exact=True)).to_be_visible()
    expect(page.get_by_text('Midday: check the display.', exact=True)).to_have_count(0)
    fill_note(page, 'Store walkthrough', 'Notes', 'Immediate attention / follow-up items', 'Closing: clean the glass.')
    finish_selected_walkthrough(page)
    assert page.evaluate("window.__checklistRequests.filter(r => r.path === '/checklists/daily/complete').map(r => r.walkthrough)") == ['opening', 'midday', 'closing']
    for label in ('opening', 'midday', 'closing'):
        expect(page.get_by_test_id(f'checklist-period-{label}').get_by_text('Done', exact=True)).to_be_visible()
    choose_walkthrough(page, 'Opening')
    expect(page.get_by_text('Sent to Reports', exact=True)).to_be_visible()
    expect(page.get_by_role('checkbox', name=EXTERIOR, exact=True)).to_be_disabled()
    expect(page.get_by_text('Opening: clean the benches.', exact=True)).to_be_visible()

    page.get_by_role('tab', name='Reports', exact=True).click()
    page.get_by_role('radio', name='Checklist reports', exact=True).click()
    groups = page.locator('[data-testid^=checklist-report-date-]')
    expect(groups).to_have_count(1)
    expect(groups.first.get_by_role('heading')).to_have_count(1)
    rows = groups.first.get_by_role('button')
    expect(rows).to_have_count(3)
    expected_notes = {'Opening': 'Opening: clean the benches.', 'Midday': 'Midday: check the display.', 'Closing': 'Closing: clean the glass.'}
    for index, (label, note) in enumerate(expected_notes.items()):
        expect(rows.nth(index)).to_have_accessible_name(re.compile(rf'Checklist report, .*, {label}, 31 of 31 complete'))
    for width in (320, 390, 768, 1024):
        page.set_viewport_size({'width': width, 'height': 844})
        assert_no_horizontal_overflow(page)
    page.set_viewport_size({'width': 390, 'height': 844})
    page.screenshot(path=str(tmp_path / 'checklist-date-group-inbox-phone.png'))
    for index, (label, note) in enumerate(expected_notes.items()):
        rows.nth(index).click()
        detail = page.get_by_test_id('checklist-report-modal')
        expect(detail.get_by_text(f'Walkthrough: {label}', exact=True)).to_be_visible()
        store_group = detail.get_by_test_id('checklist-report-section-store')
        expect(store_group.get_by_text(note, exact=True)).to_be_visible()
        for other in expected_notes.values():
            if other != note:
                expect(detail.get_by_text(other, exact=True)).to_have_count(0)
        detail.get_by_role('button', name='Close checklist report', exact=True).click()
        expect(detail).to_have_count(0)


def test_editor_switch_guard_and_restored_draft_stays_with_period(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=owner')
    fill_note(page, 'Store walkthrough', 'Notes', 'Immediate attention / follow-up items', 'Saved Opening note')
    choose_walkthrough(page, 'Midday')
    page.get_by_role('button', name='Notes', exact=True).click()
    sheet = page.get_by_test_id('checklist-editor')
    sheet.get_by_label('Immediate attention / follow-up items', exact=True).fill('Unsaved Midday note')
    expect(page.get_by_test_id('checklist-period-opening')).to_be_disabled()
    expect(page.get_by_test_id('checklist-period-closing')).to_be_disabled()
    page.reload()
    expect(page.get_by_role('heading', name='Opening walkthrough', exact=True)).to_be_visible()
    expect(page.get_by_test_id('checklist-editor')).to_have_count(0)
    expect(page.get_by_text('Saved Opening note', exact=True)).to_be_visible()
    expect(page.get_by_text('Unsaved Midday note', exact=True)).to_have_count(0)
    choose_walkthrough(page, 'Closing')
    expect(page.get_by_text('Saved Opening note', exact=True)).to_have_count(0)
    expect(page.get_by_text('Unsaved Midday note', exact=True)).to_have_count(0)
    expect(page.get_by_test_id('checklist-editor')).to_have_count(0)


def test_existing_earlier_walkthrough_is_reachable_and_not_mislabelled(page: Page, full_router_url: str):
    open_fresh(page, f'{full_router_url}/checklists?role=owner')
    expect(page.get_by_role('radio', name='Earlier walkthrough', exact=True)).to_have_count(0)
    page.get_by_role('checkbox', name=EXTERIOR, exact=True).click()
    expect(page.get_by_text('Saved', exact=True)).to_be_visible()
    page.evaluate(r"""() => {
      const d = new Date();
      const key = [...Object.keys(sessionStorage)].find(key => /^checklist\.fixture:owner:1:\d{4}-\d{2}-\d{2}:opening$/.test(key));
      const record = JSON.parse(sessionStorage.getItem(key));
      const earlier = {...record, walkthrough:'daily', shift:'Original manager shift', notes:{...record.notes, handoff:'Legacy handoff note'}};
      sessionStorage.setItem(key.replace(/:opening$/, ':daily'), JSON.stringify(earlier));
      d.setDate(d.getDate() - 1);
      const yesterday = [d.getFullYear(), d.getMonth()+1, d.getDate()].map((v,i) => String(v).padStart(i ? 2 : 4,'0')).join('-');
      const finished = {...earlier, date:yesterday, checkedIds:record.template.sections.flatMap(section => section.items.map(item => item.id)),
        version:32, completedAt:d.toISOString(), reportId:crypto.randomUUID()};
      sessionStorage.setItem(`checklist.fixture:owner:1:${yesterday}:daily`, JSON.stringify(finished));
    }""")
    page.reload()
    expect(page.get_by_role('radio', name='Earlier walkthrough', exact=True)).to_be_enabled()
    choose_walkthrough(page, 'Earlier walkthrough')
    expect(page.get_by_text('Original manager shift', exact=True)).to_be_visible()
    expect(page.get_by_text('1 of 31 complete', exact=True)).to_be_visible()
    page.get_by_role('button', name='Follow-up & accountability', exact=True).click()
    expect(page.get_by_text('Legacy handoff note', exact=True)).to_be_visible()
    choose_walkthrough(page, 'Opening')
    expect(page.get_by_text('1 of 31 complete', exact=True)).to_be_visible()
    expect(page.get_by_text('Legacy handoff note', exact=True)).to_have_count(0)
    page.get_by_role('tab', name='Reports', exact=True).click()
    page.get_by_role('radio', name='Checklist reports', exact=True).click()
    row = page.get_by_role('button', name=re.compile(r'Checklist report, .*Earlier walkthrough, 31 of 31 complete'))
    expect(row).to_have_count(1)
    row.click()
    detail = page.get_by_test_id('checklist-report-modal')
    expect(detail.get_by_text('Walkthrough: Earlier walkthrough', exact=True)).to_be_visible()
    expect(detail.get_by_text('Recorded shift: Original manager shift', exact=True)).to_be_visible()
    expect(detail.get_by_text('Legacy handoff note', exact=True)).to_be_visible()
