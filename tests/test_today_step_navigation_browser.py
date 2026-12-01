"""Three-step preparation, guarded return input and report-preview handoff."""
import re

from fastapi.testclient import TestClient
import pytest
playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.station_settings_service import StationSettingsService
from station_client import provision_station
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


@pytest.fixture
def app_page(station):
    service = StationSettingsService()
    service.mutate_configuration('activate', station, service.snapshot()['revision'])
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium_executable(pw), headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': 1500, 'height': 1000})
        page.set_default_timeout(15000)
        errors, writes = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def route_request(route):
            request = route.request
            path = request.url.split('http://127.0.0.1:18987', 1)[-1]
            response = client.request(request.method, path, headers=request.headers, content=request.post_data_buffer)
            if request.method == 'PUT': writes.append((path, response.status_code))
            route.fulfill(status=response.status_code, body=response.content, headers=dict(response.headers))
        page.route('**/*', route_request)
        yield page, writes
        assert errors == [], errors
        browser.close()


def test_three_steps_save_returns_and_enter_preview(station, tmp_path, app_page):
    FinancialFactService().save(station, '2026-09-30', data(), 0, '合成导航核验')
    page, writes = app_page
    page.goto('http://127.0.0.1:18987/#today')
    bar = page.locator('#workflow-steps')
    playwright.expect(bar.locator('button')).to_have_count(3)
    third = bar.get_by_role('button', name=re.compile(r'^第3步'))
    playwright.expect(third).to_be_disabled()
    for step, label, picker in [(1, '重新上传订单', 'smart-import-order-files'),
                                (2, '选择综合班报', 'smart-import-shift-files')]:
        bar.get_by_role('button', name=re.compile(f'^第{step}步')).click()
        with page.expect_file_chooser() as chosen:
            page.get_by_role('button', name=label, exact=True).click()
        assert chosen.value.element.get_attribute('id') == picker
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='暂不上传班报', exact=True).click()
    field = page.get_by_label('92#回罐升数', exact=True)
    playwright.expect(field).to_have_value('1')
    playwright.expect(third).to_have_attribute('aria-current', 'step')
    playwright.expect(page.locator('#today-header')).not_to_be_visible()
    field.fill('59.92')
    page.once('dialog', lambda dialog: dialog.dismiss())
    bar.locator('[data-workflow-jump="1"]').click()
    playwright.expect(third).to_have_attribute('aria-current', 'step')
    playwright.expect(field).to_have_value('59.92')
    assert writes == []
    field.fill('')
    page.get_by_role('button', name='保存回罐并更新价档', exact=True).click()
    playwright.expect(page.get_by_role('heading', name='数据准备完成', exact=True)).to_be_visible()
    playwright.expect(page.locator('.home-progress-ring')).to_have_attribute('aria-valuenow', '3')
    assert any(path.endswith('/daily-returns') and status == 200 for path, status in writes)
    # The step belongs to the Vue progress item even if the DOM attributes change.
    third.evaluate("button => button.removeAttribute('data-workflow-jump')")
    third.click()
    playwright.expect(field).to_have_value('0')
    page.get_by_role('button', name='返回数据准备完成', exact=True).click()
    page.get_by_role('button', name='进入报表预览', exact=True).click()
    playwright.expect(page.locator('#topbar-page-title')).to_have_text('报表预览')
    page.locator('#report-preview-app .report-paper').first.wait_for()
    page.screenshot(path=str(tmp_path/'three-step-preview.png'), full_page=True)


@pytest.mark.parametrize('switch_station', [False, True], ids=['business-day', 'station'])
def test_report_draft_at_topbar_context_change(station, tmp_path, app_page, switch_station):
    day = '2026-09-30'
    other_day = day if switch_station else '2026-09-29'
    other_station = '导航测试乙站' if switch_station else station
    if switch_station:
        provision_station(other_station)
        orders = OrderRecordQueryService().load_business_day_workbook(station, day)
        OrderImportWorkflowService().record(
            'other.xlsx', 'other-hash', tmp_path / 'other.xlsx', {day: orders}, other_station
        )
    service = FinancialFactService()
    for site, date, amount in [(station, day, '12'), (other_station, other_day, '34')]:
        facts = data()
        facts.update(confirmed=False, payment_recharge_refund=amount)
        if switch_station and site == other_station:
            facts['settlements'] = []
        service.save(site, date, facts, 0, '导航测试基数', system_update=True)

    page, _ = app_page
    page.goto('http://127.0.0.1:18987/#report-preview')
    preview = page.locator('#report-preview-app')
    cell = preview.locator('[data-sheet="班结收款明细"] [data-address="J5"]')
    undo = preview.get_by_role('button', name='撤销上一步修改', exact=True)
    redo = preview.get_by_role('button', name='恢复上一步修改', exact=True)
    selector = page.locator('#station-select' if switch_station else '#business-day-select')
    origin, target = (station, other_station) if switch_station else (day, other_day)
    expect = playwright.expect
    expect(cell).to_have_text('12.00')
    cell.click()
    preview.locator('.sheet-cell-input').fill('56')
    selector.select_option(target)
    decision = page.get_by_role('dialog', name='有未保存修改')
    decision.get_by_role('button', name='继续编辑', exact=True).click()
    expect(selector).to_have_value(origin)
    expect(cell).to_have_text('56.00')
    expect(undo).to_be_enabled()

    selector.select_option(target)
    decision.get_by_role('button', name='放弃修改并离开', exact=True).click()
    expect(selector).to_have_value(target)
    expect(cell).to_have_text('34.00')
    expect(undo).to_be_disabled()
    expect(redo).to_be_disabled()
    selector.select_option(origin)
    expect(cell).to_have_text('12.00')
    expect(undo).to_be_disabled()
    expect(redo).to_be_disabled()
    assert service.view(station, day)['data']['payment_recharge_refund'] == '12'
    assert service.view(other_station, other_day)['data']['payment_recharge_refund'] == '34'


def test_save_fixed_prices_opens_handover_prices(station, app_page):
    page, writes = app_page
    page.goto('http://127.0.0.1:18987/#today')
    page.locator('#workflow-steps [data-workflow-jump="2"]').click()
    page.on('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='暂不上传班报', exact=True).click()
    page.get_by_role('button', name='固定优惠价', exact=True).click()
    price = page.get_by_label('92#固定优惠价 1', exact=True)
    price.fill('7.80')
    price.fill('7a80')
    playwright.expect(price).to_have_value('7.80')
    page.get_by_role('button', name='试算价档', exact=True).click()
    playwright.expect(page.locator('.daily-price-results')).to_be_visible()
    page.get_by_role('button', name='保存价格并生成价档', exact=True).click()
    preview = page.locator('#report-preview-app')
    playwright.expect(preview.get_by_role('button', name='价档明细', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert sum(path.endswith('/daily-prices') and status == 200 for path, status in writes) == 1
