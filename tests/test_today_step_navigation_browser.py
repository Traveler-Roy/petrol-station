"""Full application clicks through nonadjacent steps with real draft guards/API."""
from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest
playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.station_settings_service import StationSettingsService
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


def test_step_clicks_preserve_progress_and_guard_price_return_and_report_drafts(station, tmp_path):
    service = StationSettingsService()
    service.mutate_configuration('activate', station, service.snapshot()['revision'])
    FinancialFactService().save(station, '2026-09-30', data(), 0, '合成导航核验')
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium_executable(pw), headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width':1500, 'height':1000})
        page.set_default_timeout(15000)
        errors, writes = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def route_request(route):
            request = route.request
            path = request.url.split('http://127.0.0.1:18987', 1)[-1]
            response = client.request(request.method, path, headers=request.headers, content=request.post_data_buffer)
            if request.method in ('PUT', 'DELETE'):
                writes.append((path, response.status_code))
            route.fulfill(status=response.status_code, body=response.content, headers=dict(response.headers))
        page.route('**/*', route_request)
        page.goto('http://127.0.0.1:18987/#today')
        bar = page.locator('#workflow-steps')
        bar.locator('button').first.wait_for()
        playwright.expect(page.locator('#today-completion-status')).to_have_text('进行到第 2 步')
        def step(number): return bar.locator(f'[data-workflow-jump="{number}"]')
        def jump(number):
            playwright.expect(step(number)).to_be_enabled()
            step(number).click()
            playwright.expect(step(number)).to_have_attribute('aria-current', 'step')
        jump(7)
        playwright.expect(page.locator('#workflow-current-task h2')).to_have_text('生成今天的经营报表')
        jump(4)
        returns = page.get_by_label('92#回罐升数', exact=True)
        playwright.expect(returns).to_be_enabled()
        returns.fill('123.456')
        page.once('dialog', lambda dialog: dialog.dismiss())
        step(3).click()
        playwright.expect(step(4)).to_have_attribute('aria-current', 'step')
        playwright.expect(returns).to_have_value('123.456')
        page.once('dialog', lambda dialog: dialog.accept())
        jump(3)
        module = page.get_by_role('region', name='销售明细整理')
        price = module.get_by_label('采用价位', exact=True)
        playwright.expect(price).to_be_enabled()
        price.fill('7.93')
        module.get_by_role('button', name='选中全部筛选结果', exact=True).click()
        module.get_by_role('button', name='合并／移入目标档', exact=True).click()
        page.once('dialog', lambda dialog: dialog.dismiss())
        step(6).click()
        playwright.expect(step(3)).to_have_attribute('aria-current', 'step')
        playwright.expect(price).to_have_value('7.93')
        module.get_by_role('button', name='保存整理', exact=True).click()
        playwright.expect(module.get_by_text('整理已保存，报表尚未改变。', exact=True)).to_be_visible()
        playwright.expect(step(3)).to_have_attribute('aria-current', 'step')
        module.get_by_role('button', name='撤销整理', exact=True).click()
        module.get_by_role('button', name='保存整理', exact=True).click()
        playwright.expect(module.get_by_text('整理已保存，报表尚未改变。', exact=True)).to_be_visible()
        module.get_by_role('button', name='恢复整理', exact=True).click()
        writes.clear()
        page.once('dialog', lambda dialog: dialog.accept())
        jump(6)
        playwright.expect(page.get_by_placeholder('姓名或工号（选填）')).to_be_visible()
        jump(2); jump(1); jump(5)
        report = page.locator('#today-handover-app')
        report.locator('.report-paper').first.wait_for()
        playwright.expect(bar).to_be_visible()
        playwright.expect(page.locator('#workflow-return-previous-step')).to_have_count(0)
        assert writes == [], writes
        report.get_by_role('tab', name='油交接班表', exact=True).click()
        signature = report.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')
        signature.click()
        report.locator('.sheet-cell-input').fill('跳转测试收银员')
        report.locator('.sheet-cell-input').press('Enter')
        step(4).click()
        dialog = page.locator('dialog.preview-unsaved-dialog')
        playwright.expect(dialog).to_be_visible()
        # A second navigation intent cannot create another prompt or change target.
        playwright.expect(step(3)).to_be_disabled()
        dialog.get_by_role('button', name='取消', exact=True).click()
        playwright.expect(signature).to_contain_text('跳转测试收银员')
        playwright.expect(step(5)).to_have_attribute('aria-current', 'step')
        step(4).click()
        dialog.get_by_role('button', name='保存并继续', exact=True).click()
        playwright.expect(step(4)).to_have_attribute('aria-current', 'step')
        assert any('report_signatures' in path and code == 200 for path, code in writes), writes
        jump(5)
        report.get_by_role('tab', name='油交接班表', exact=True).click()
        playwright.expect(signature).to_contain_text('跳转测试收银员')
        # The completion/progress source remains server-owned after browsing.
        playwright.expect(page.locator('#today-completion-status')).to_have_text('进行到第 2 步')
        jump(7)
        page.screenshot(path=str(tmp_path/'steps-desktop.png'), full_page=True)
        page.set_viewport_size({'width':390, 'height':844})
        step(4).focus(); step(4).press('Enter')
        playwright.expect(step(4)).to_have_attribute('aria-current', 'step')
        playwright.expect(returns).to_be_visible()
        assert bar.evaluate('el=>el.scrollWidth<=el.clientWidth')
        page.screenshot(path=str(tmp_path/'steps-mobile.png'), full_page=True)
        assert errors == [], errors
        browser.close()
