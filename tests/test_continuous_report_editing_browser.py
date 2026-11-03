"""Hold real API calculations while users keep editing, saving and exporting."""
import json
import subprocess
from pathlib import Path
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


def test_slow_recalculation_preserves_next_input_coalesces_and_cannot_overwrite_save(station, tmp_path):
    root=Path(__file__).resolve().parents[1]
    facts=data();facts['confirmed']=False
    FinancialFactService().save(station,'2026-09-30',facts,0,'合成连续编辑')
    ShiftWorkflowService().save_draft('2026-09-30',{'tank_rows':[dict(tank_no=1,oil='92#',opening_liters=100,closing_liters=90)]},station,0,reason='合成库存')
    entry,bundle=tmp_path/'entry.js',tmp_path/'browser.js'
    entry.write_text(f"""
import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},getBusinessDate:()=> '2026-09-30',registerDraftGuard:()=>()=>{{}}}});
window.workbench=createApp(PreviewWorkbench).mount('#report-preview-app');window.workbench.loadPreview('2026-09-30');
""")
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife','--alias:vue=vue/dist/vue.esm-bundler.js','--loader:.css=empty','--define:__VUE_OPTIONS_API__=true','--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],check=True,capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="report-preview-app"></div><script src="/browser.js"></script></body></html>'
    held=[];requests=[];errors=[]
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1500,'height':1000});page.set_default_timeout(10000)
        page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
        def route_request(route):
            request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/browser.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            if path.endswith('/report-draft-preview'):
                assert response.status_code==200,response.text
                requests.append(request.post_data_json);held.append((route,response));return
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        page.wait_for_function('window.workbench?.financialEditor?.baseline')
        # The worksheet remains available when financial facts/cash are missing;
        # informational reminder lists and the duplicate save-status strip stay hidden.
        page.wait_for_function('!window.workbench.loading')
        assert page.evaluate('window.workbench.reportNotes.length') > 0
        playwright.expect(page.locator('.preview-edit-status, .preview-help-details')).to_have_count(0)
        playwright.expect(page.locator('#report-preview-app')).not_to_contain_text('交班表现金尚未录入')
        page.get_by_role('tab',name='销售日报',exact=True).click()
        playwright.expect(page.locator('[data-sheet="销售快报"] [data-address="C3"]')).to_have_text('0.01')
        page.get_by_role('button',name='快报明细',exact=True).click()
        playwright.expect(page.locator('[data-sheet="快报明细"] [data-address="D3"]')).to_have_text('0.01')
        def next_request():
            for _ in range(100):
                if held:break
                page.wait_for_timeout(30)
            assert len(held)==1,held
        def release():
            route,response=held.pop(0)
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
            page.wait_for_timeout(40)
        def edit(target,value,commit=True):
            target.click();field=page.locator('.sheet-cell-input');playwright.expect(field).to_be_focused();field.fill(value)
            if commit:field.press('Enter')
            return field
        page.get_by_role('tab',name='油交接班表',exact=True).click()
        def tank(field):return page.locator('td[data-cell-target*=\'"field":"tank.0.'+field+'"\']')
        def outflow():return tank('closing_liters').locator('xpath=..').locator('[data-address^="J"]')
        header=page.locator('.report-paper-section[data-section="tanks"] tr').first.locator('[data-address^="J"]')
        for side in ('Top','Right','Bottom','Left'):
            assert header.evaluate('(el,side)=>getComputedStyle(el)["border"+side+"Style"]',side)=='solid'
        edit(tank('opening_liters'),'5952');next_request()
        raw=edit(tank('closing_liters'),'5570',commit=False)
        release()  # Reply for the previous cell arrives during this raw input.
        playwright.expect(raw).to_have_value('5570');playwright.expect(raw).to_be_focused()
        raw.fill('5571');raw.press('Enter');next_request()
        edit(tank('incoming_liters'),'100')
        page.wait_for_timeout(250)
        assert len(held)==1 and len(requests)==2  # Coalesce behind one in-flight job.
        release();next_request();release()
        page.wait_for_function('!window.workbench.factPreviewBusy')
        playwright.expect(outflow()).to_have_text('481')
        playwright.expect(tank('closing_liters')).to_have_text('5571')
        page.get_by_role('tab',name='班结收款明细',exact=True).click()
        def receipt(channel):return page.locator('td[data-cell-target*=\'"channel_id":"'+channel+'"\'][data-cell-target*=\'"field":"non_oil_sales"\']')
        edit(receipt('cash'),'40');next_request()
        edit(receipt('member'),'60');page.wait_for_timeout(250)
        assert len(held)==1
        release();next_request();release()
        page.wait_for_function('!window.workbench.factPreviewBusy')
        playwright.expect(page.locator('[data-sheet="班结收款明细"] [data-address="C6"]')).to_have_text('100.00')
        edit(receipt('cash'),'65');next_request()
        failed,_=held.pop(0);failed.fulfill(status=500,json={'detail':'合成计算失败'})
        retry=page.get_by_role('button',name='重试计算',exact=True)
        playwright.expect(retry).to_be_visible()
        receipt('member').click();playwright.expect(page.locator('.sheet-cell-input')).to_be_focused()
        page.locator('.sheet-cell-input').press('Escape')
        retry.click();next_request();release()
        page.wait_for_function('!window.workbench.factPreviewBusy')
        playwright.expect(page.locator('[data-sheet="班结收款明细"] [data-address="C6"]')).to_have_text('125.00')
        edit(receipt('cash'),'70');next_request()
        edit(receipt('cash'),'75')
        # Saving never needs a transient preview response; the server validates
        # and recalculates the persisted facts itself.
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        release()  # An older reply must not repaint the newly loaded revision.
        playwright.expect(page.locator('[data-sheet="班结收款明细"] [data-address="C6"]')).to_have_text('135.00')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        playwright.expect(receipt('cash')).to_have_text('75')
        page.get_by_role('tab',name='油交接班表',exact=True).click()
        playwright.expect(outflow()).to_have_text('481')
        page.get_by_role('button',name='新增实体罐',exact=True).first.click();next_request()
        assert page.evaluate('window.workbench.factPreviewStructurePending')
        tank('opening_liters').click()
        playwright.expect(page.locator('.sheet-cell-input')).to_have_count(0)
        release();page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.factPreviewStructurePending')
        page.get_by_role('button',name='删除第2行实体罐',exact=True).click();next_request();release()
        page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.factPreviewStructurePending')
        playwright.expect(outflow()).to_have_text('481')
        page.locator('.report-paper-section[data-section="tanks"]').screenshot(path=str(tmp_path/'tank-header-complete.png'))
        with page.expect_download() as downloaded:
            page.get_by_role('button',name='下载预览版',exact=True).click()
        target=tmp_path/'handover.xlsx';downloaded.value.save_as(target)
        from openpyxl import load_workbook
        book=load_workbook(target,data_only=True);ws=book.active
        row=next(r[0].row for r in ws if r[0].value=='罐号')
        assert ws[f'J{row+1}'].value==481
        assert ws[f'J{row}'].border.top.style=='thin';book.close()
        assert not errors,errors
        browser.close()
