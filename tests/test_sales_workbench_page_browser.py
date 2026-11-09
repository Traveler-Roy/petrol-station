"""Full app: independent workbench entry, grouping, isolated save, guards and return."""
from fastapi.testclient import TestClient
import pytest
pw=pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.station_settings_service import StationSettingsService
from petrol_station_app.sales_workbench_service import SalesWorkbenchService
from test_financial_fact_service import station,data
from report_preview_browser_audit import chromium_executable

def test_independent_workbench_flow(station,tmp_path):
    settings=StationSettingsService();settings.mutate_configuration('activate',station,settings.snapshot()['revision'])
    facts=FinancialFactService();before=facts.save(station,'2026-09-30',data(),0,'独立页面测试')
    with TestClient(app) as client,pw.sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chromium_executable(p),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1500,'height':1000});page.set_default_timeout(15000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def handle(route):
            r=route.request;path=r.url.split('http://127.0.0.1:18987',1)[-1]
            result=client.request(r.method,path,headers=r.headers,content=r.post_data_buffer)
            route.fulfill(status=result.status_code,body=result.content,headers=dict(result.headers))
        page.route('**/*',handle);page.goto('http://127.0.0.1:18987/#today');page.wait_for_load_state('networkidle')
        page.locator('[data-workflow-jump="3"]').click()
        assert page.get_by_role('region',name='销售明细整理',exact=True).count()==0
        page.get_by_role('button',name='进入销售明细整理',exact=True).click()
        pw.expect(page).to_have_url('http://127.0.0.1:18987/#sales-workbench')
        module=page.get_by_role('region',name='销售明细整理',exact=True)
        module.get_by_role('button',name='打开调整工具',exact=True).click()
        price=module.get_by_label('92#销售单价',exact=True);price.fill('8');price.press('Tab')
        module.get_by_role('button',name='取消',exact=True).click()
        assert price.input_value()!='8'
        module.get_by_role('button',name='打开调整工具',exact=True).click()
        price.fill('9');price.press('Tab')
        module.get_by_role('button',name='应用修改',exact=True).click()
        pw.expect(module.get_by_role('button',name='打开调整工具',exact=True)).to_be_enabled()
        page.once('dialog',lambda d:d.dismiss())
        page.get_by_role('button',name='返回今日工作，继续回罐核对',exact=True).click()
        pw.expect(page).to_have_url('http://127.0.0.1:18987/#sales-workbench')
        def save_progress():
            with page.expect_response(lambda r:r.request.method=='PUT' and r.url.endswith('/sales-workbench')) as response:
                module.get_by_role('button',name='保存进度',exact=True).click()
            assert response.value.status==200
            pw.expect(module.get_by_role('button',name='重新读取',exact=True)).to_be_enabled()
        save_progress();assert facts.view(station,'2026-09-30')['revision']==before['revision']
        module.get_by_role('button',name='撤销',exact=True).click();save_progress()
        module.get_by_role('button',name='恢复',exact=True).click();save_progress()
        assert SalesWorkbenchService().view(station,'2026-09-30')['document']['groups'][0]['unit_price']=='9'
        module.get_by_role('button',name='调整完成，选择报表',exact=True).click()
        module.get_by_role('button',name='保存整理并查看报表替换',exact=True).click()
        draft=module.get_by_role('region',name='目标报表草稿')
        draft.get_by_role('button',name='确认保存此报表',exact=True).click()
        pw.expect(draft.get_by_role('button',name='确认保存此报表',exact=True)).to_be_disabled()
        pw.expect(module.get_by_role('button',name='重新读取',exact=True)).to_be_enabled()
        after=facts.view(station,'2026-09-30')['data'];assert after['sales_price_rows'][0]['unit_price']=='9'
        for key in ('price_tiers','pumps','settlements'):assert after[key]==before['data'][key]
        page.get_by_role('button',name='返回今日工作，继续回罐核对',exact=True).click()
        pw.expect(page.locator('[data-workflow-jump="4"]')).to_have_attribute('aria-current','step')
        # Sidebar entry opens the same independent page.
        page.locator('#global-nav-toggle').click()
        page.locator('#global-nav-drawer [data-target-view="sales-workbench"]').click()
        pw.expect(page).to_have_url('http://127.0.0.1:18987/#sales-workbench')
        page.reload();page.wait_for_load_state('networkidle')
        pw.expect(page.get_by_label('92#销售单价',exact=True)).to_have_value('9')
        page.screenshot(path=str(tmp_path/'workbench-wide.png'),full_page=True)
        page.set_viewport_size({'width':900,'height':900});page.screenshot(path=str(tmp_path/'workbench-narrow.png'),full_page=True)
        # Report entry carries report target; returning restores the report page.
        page.set_viewport_size({'width':1500,'height':1000})
        page.locator('#global-nav-toggle').click()
        page.locator('#global-nav-drawer [data-target-view="report-preview"]').click()
        report=page.locator('#report-preview-app')
        report.get_by_role('tab',name='油交接班表',exact=True).click()
        signature=report.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')
        signature.click();report.locator('.sheet-cell-input').fill('入口保护测试');report.locator('.sheet-cell-input').press('Enter')
        report.get_by_role('button',name='销售明细整理',exact=True).click()
        unsaved=page.locator('dialog.preview-unsaved-dialog');pw.expect(unsaved).to_be_visible()
        unsaved.get_by_role('button',name='取消',exact=True).click()
        pw.expect(page).to_have_url('http://127.0.0.1:18987/#report-preview')
        report.get_by_role('button',name='销售明细整理',exact=True).click()
        unsaved.get_by_role('button',name='放弃修改',exact=True).click()
        pw.expect(page).to_have_url('http://127.0.0.1:18987/#sales-workbench')
        module.get_by_role('button',name='调整完成，选择报表',exact=True).click()
        pw.expect(module.get_by_role('radio',name='油交接班 · 价档明细',exact=True)).to_be_checked()
        page.get_by_role('button',name='返回报表',exact=True).click()
        pw.expect(page).to_have_url('http://127.0.0.1:18987/#report-preview')
        assert not errors,errors
        browser.close()
