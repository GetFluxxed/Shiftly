"""Compact Reports sheets preserve context and guard report submission."""
import re
from uuid import uuid4

from playwright.sync_api import Page, expect

from tests.inventory_services.test_rendered_full_navigation import full_router_bundle, full_router_url


def fixture_requests(page: Page, path: str, method: str) -> int:
    return page.evaluate(
        "([path, method]) => window.__fixtureRequests.filter(request => "
        "request.path === path && request.method === method).length",
        [path, method],
    )


def fixture_request_ids(page: Page, path: str) -> list[str]:
    return page.evaluate(
        "path => window.__fixtureRequests.filter(request => request.path === path "
        "&& request.method === 'POST').map(request => request.requestId)",
        path,
    )


def assert_no_horizontal_overflow(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def open_fresh(page: Page, url: str) -> None:
    marker = str(uuid4())
    page.add_init_script("""
        const marker = new URL(location.href).searchParams.get('__fresh');
        if (marker && sessionStorage.getItem('__testFresh') !== marker) {
          sessionStorage.clear();
          sessionStorage.setItem('__testFresh', marker);
        }
    """)
    separator = "&" if "?" in url else "?"
    page.goto(f"{url}{separator}__fresh={marker}")


def test_compact_report_types_and_shift_sheet_preserve_the_list(page: Page, full_router_url: str):
    page.set_viewport_size({"width": 320, "height": 480})
    open_fresh(page, f"{full_router_url}/reports?role=owner&reports-count=6")

    shift = page.get_by_role("radio", name="Shift reports", exact=True)
    production = page.get_by_role("radio", name="Production reports", exact=True)
    shift.click()
    row = page.get_by_role("button", name=re.compile(r"Fixture Crew 06, closing shift"))
    expect(row).to_be_visible()
    expect(shift).to_be_checked()
    expect(production).not_to_be_checked()
    expect(page.get_by_role("button", name="Write a report", exact=True)).to_be_visible()
    assert_no_horizontal_overflow(page)

    row.scroll_into_view_if_needed()
    expect(row).to_be_visible()
    expect(row).to_be_in_viewport()
    workspace = page.get_by_test_id("workspace-scroll")
    list_scroll = workspace.evaluate("element => element.scrollTop")
    assert list_scroll > 0
    row.click()
    sheet = page.get_by_test_id("shift-report-modal")
    expect(sheet).to_be_visible()
    expect(sheet.get_by_role("heading", name="Shift report", exact=True)).to_be_visible()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(sheet).to_have_count(0)
    expect(row).to_be_visible()
    assert workspace.evaluate("element => element.scrollTop") == list_scroll

    production.click()
    expect(production).to_be_checked()
    expect(shift).not_to_be_checked()
    assert_no_horizontal_overflow(page)


def test_report_writer_preserves_draft_across_close_and_reload(page: Page, full_router_url: str):
    page.set_viewport_size({"width": 390, "height": 844})
    open_fresh(page, f"{full_router_url}/reports?role=owner")
    page.get_by_role("button", name="Write a report", exact=True).click()
    writer = page.get_by_test_id("report-composer-modal")
    expect(writer.get_by_role("heading", name="Write a report", exact=True)).to_be_visible()
    notes = writer.get_by_label("Shift notes", exact=True)
    notes.fill("Keep this handoff through close and reload.")
    writer.get_by_role("button", name="Close report writer", exact=True).click()
    expect(writer).to_have_count(0)

    page.get_by_role("button", name="Write a report", exact=True).click()
    expect(page.get_by_label("Shift notes", exact=True)).to_have_value("Keep this handoff through close and reload.")
    page.reload()
    writer = page.get_by_test_id("report-composer-modal")
    expect(writer).to_be_visible()
    expect(writer.get_by_label("Shift notes", exact=True)).to_have_value("Keep this handoff through close and reload.")
    assert_no_horizontal_overflow(page)


def test_pending_and_uncertain_report_send_cannot_duplicate(page: Page, full_router_url: str):
    open_fresh(page, f"{full_router_url}/reports?role=owner&report-send=pending")
    page.get_by_role("button", name="Write a report", exact=True).click()
    writer = page.get_by_test_id("report-composer-modal")
    writer.get_by_label("Shift notes", exact=True).fill("A pending send must lock this sheet.")
    writer.get_by_role("button", name="Send shift report", exact=True).click()
    expect(writer.get_by_role("button", name="Close report writer", exact=True)).to_be_disabled()
    page.keyboard.press("Escape")
    expect(writer).to_be_visible()
    assert fixture_requests(page, "/reports", "POST") == 1
    page.evaluate("window.__reportSendGate.release()")
    expect(writer.get_by_role("heading", name="Report sent", exact=True)).to_be_visible()
    assert fixture_requests(page, "/reports", "POST") == 1
    writer.get_by_role("button", name="Return to reports", exact=True).click()

    open_fresh(page, f"{full_router_url}/reports?role=owner&report-send=uncertain")
    page.get_by_role("button", name="Write a report", exact=True).click()
    writer = page.get_by_test_id("report-composer-modal")
    writer.get_by_label("Shift notes", exact=True).fill("Do not send this uncertain handoff twice.")
    writer.get_by_role("button", name="Send shift report", exact=True).click()
    expect(writer.get_by_text("Submission could not be confirmed.", exact=False)).to_be_visible()
    expect(writer.get_by_role("button", name="Send shift report", exact=True)).to_be_disabled()
    assert fixture_requests(page, "/reports", "POST") == 1
    page.reload()
    expect(page.get_by_test_id("report-composer-modal").get_by_text(
        "Submission could not be confirmed.", exact=False)).to_be_visible()
    assert fixture_requests(page, "/reports", "POST") == 0


def test_production_detail_and_forecast_are_scoped_read_only_sheets(page: Page, full_router_url: str):
    page.set_viewport_size({"width": 390, "height": 844})
    open_fresh(page, f"{full_router_url}/reports?role=owner")
    page.get_by_role("radio", name="Production reports", exact=True).click()
    assert fixture_requests(page, "/production/forecast", "GET") == 0

    page.get_by_role("button", name="Show forecast", exact=True).click()
    forecast = page.get_by_test_id("production-forecast-modal")
    expect(forecast.get_by_role("heading", name="Production forecast", exact=True)).to_be_visible()
    expect(forecast.get_by_text("2026-10-29 · Fixture vanilla gelato · 1 batch", exact=True)).to_be_visible()
    assert fixture_requests(page, "/production/forecast", "GET") == 1
    assert fixture_requests(page, "/production/forecast", "POST") == 0
    forecast.get_by_role("button", name="Close forecast", exact=True).click()

    row = page.get_by_role("button", name=re.compile(r"Fixture Store, 2026-10-29, 1 flavors, 1 batches"))
    row.click()
    detail = page.get_by_test_id("production-report-modal")
    expect(detail.get_by_role("heading", name="Production report", exact=True)).to_be_visible()
    detail.get_by_role("button", name="Show forecast", exact=True).click()
    forecast = page.get_by_test_id("production-forecast-modal")
    expect(forecast).to_be_visible()
    assert fixture_requests(page, "/production/forecast", "GET") == 2
    forecast.get_by_role("button", name="Close forecast", exact=True).click()
    expect(detail).to_be_visible()

    for width in (320, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        expect(detail).to_be_visible()
        assert_no_horizontal_overflow(page)

    detail.get_by_role("button", name="Close production report", exact=True).click()
    expect(row).to_be_visible()


def test_report_capabilities_hide_unavailable_controls(page: Page, full_router_url: str):
    open_fresh(page, f"{full_router_url}/reports?role=crew")
    expect(page.get_by_role("radio", name="Shift reports", exact=True)).to_be_visible()
    expect(page.get_by_role("radio", name="Production reports", exact=True)).to_have_count(0)

    open_fresh(page, f"{full_router_url}/reports?role=production")
    page.get_by_role("radio", name="Production reports", exact=True).click()
    expect(page.get_by_role("button", name="Show forecast", exact=True)).to_have_count(0)


def test_shift_reports_empty_and_error_states_keep_refresh_available(page: Page, full_router_url: str):
    open_fresh(page, f"{full_router_url}/reports?role=owner&reports-count=0")
    expect(page.get_by_role("heading", name="No shift reports", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Refresh shift reports", exact=True)).to_be_visible()

    open_fresh(page, f"{full_router_url}/reports?role=owner&reports-read=error")
    expect(page.get_by_text("Fixture reports unavailable.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Refresh shift reports", exact=True)).to_be_visible()


def test_uncertain_forecast_retry_reuses_request_id_after_close_and_reopen(page: Page, full_router_url: str):
    open_fresh(page, f"{full_router_url}/reports?role=owner&forecast-send=uncertain")
    page.get_by_role("radio", name="Production reports", exact=True).click()
    page.get_by_role("button", name="Show forecast", exact=True).click()
    forecast = page.get_by_test_id("production-forecast-modal")
    expect(forecast.get_by_role("button", name="Regenerate forecast", exact=True)).to_be_visible()
    assert fixture_requests(page, "/production/forecast", "GET") == 1
    assert fixture_requests(page, "/production/forecast", "POST") == 0

    forecast.get_by_role("button", name="Regenerate forecast", exact=True).click()
    expect(forecast.get_by_text("Fixture could not confirm the forecast request.", exact=True)).to_be_visible()
    first_ids = fixture_request_ids(page, "/production/forecast")
    assert len(first_ids) == 1 and re.fullmatch(r"[0-9a-f-]{36}", first_ids[0])
    forecast.get_by_role("button", name="Close forecast", exact=True).click()

    page.get_by_role("button", name="Show forecast", exact=True).click()
    forecast = page.get_by_test_id("production-forecast-modal")
    expect(forecast.get_by_role("button", name="Regenerate forecast", exact=True)).to_be_visible()
    assert fixture_requests(page, "/production/forecast", "GET") == 2
    assert fixture_requests(page, "/production/forecast", "POST") == 1
    forecast.get_by_role("button", name="Regenerate forecast", exact=True).click()
    expect(forecast.get_by_text("Fixture could not confirm the forecast request.", exact=True)).to_be_visible()

    request_ids = fixture_request_ids(page, "/production/forecast")
    assert request_ids == [first_ids[0], first_ids[0]]
