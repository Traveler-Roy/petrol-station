"""Exercise the customer worklist in the built UI with an isolated station."""
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from report_preview_browser_audit import chromium_executable
from test_analytics_v2_api import activate
from test_financial_fact_service import station

playwright = pytest.importorskip("playwright.sync_api")


def test_customer_worklist_and_lookup_from_empty_group(station, tmp_path):
    activate(station)
    origin = "http://127.0.0.1:18989"
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        # Exercise both representations with the same real synthetic customer.
        customer = client.get("/api/analytics/customer-search?q=00138").json()["items"][0]
        browser = pw.chromium.launch(executable_path=chromium_executable(pw), args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def route_app(route):
            request = route.request
            url = urlsplit(request.url)
            if url.path.startswith("/api/desktop/session"):
                return route.fulfill(status=204)
            if url.path == "/api/startup":
                return route.fulfill(json={"state": "ready"})
            response = client.request(request.method, request.url.removeprefix(origin),
                                      headers=request.headers, content=request.post_data_buffer)
            if url.path == "/api/analytics/customer-actions":
                data = response.json()
                action = parse_qs(url.query)["action"][0]
                data["items"] = [customer] if action == "maintain" else []
                data["summary"].update(candidate_count=len(data["items"]), recommended_count=len(data["items"]))
                return route.fulfill(json=data)
            return route.fulfill(status=response.status_code, body=response.content, headers=dict(response.headers))

        page.route("**/*", route_app)
        page.goto(origin)
        page.get_by_role("button", name="客户运营", exact=True).click()
        expect = playwright.expect
        repurchase = page.get_by_role("tab", name="促进复购", exact=False)
        repurchase.click()
        expect(page.get_by_text("当前没有复购跟进人选", exact=True)).to_be_visible()
        expect(page.locator("#customer-detail-pane")).to_be_hidden()
        expect(page.locator(".followup-coverage")).to_be_visible()
        page.screenshot(path=str(tmp_path / "customer-worklist.png"))
        page.get_by_text("查看分群依据", exact=True).click()
        expect(page.locator("#customer-action-rule")).to_be_visible()
        page.get_by_role("button", name="身份核对", exact=True).click()
        dialog = page.get_by_role("dialog", name="身份核对与待确认跟进")
        expect(dialog.get_by_text("当前资料：", exact=False)).to_be_visible()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        page.locator("#customer-platform-entry").click()
        expect(page.get_by_role("dialog", name="疑似平台账户")).to_be_visible()
        page.locator("#customer-platform-close").click()
        page.get_by_role("button", name="客户查询", exact=True).click()
        page.get_by_label("查询内容").fill("00138")
        page.get_by_role("button", name="查询", exact=True).click()
        page.locator("#customer-lookup-results button").first.click()
        expect(page.locator("#customer-detail-pane").get_by_role("heading", name=customer["customer_id"])).to_be_visible()
        page.get_by_role("button", name="返回跟进名单").click()
        expect(page.get_by_text("当前没有复购跟进人选", exact=True)).to_be_visible()
        repurchase.focus()
        page.keyboard.press("ArrowRight")
        expect(page.locator(".customer-nav-item.selected")).to_be_visible()
        expect(page.get_by_role("button", name="记录跟进")).to_be_visible()
        page.set_viewport_size({"width": 680, "height": 820})
        page.locator(".customer-nav-item.selected").click()
        expect(page.get_by_role("button", name="记录跟进")).to_be_visible()
        page.get_by_role("button", name="返回跟进名单").click()
        expect(page.locator(".customer-nav-item.selected")).to_be_visible()
        page.get_by_role("tab", name="流失预警", exact=False).click()
        expect(page.get_by_text("流失预警暂不可判断", exact=True)).to_be_visible()
        assert not errors, errors
        browser.close()
