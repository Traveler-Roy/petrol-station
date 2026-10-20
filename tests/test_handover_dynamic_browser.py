"""Real Vue clicks + real API, with synthetic data and no listening server."""
import json
from decimal import Decimal
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

playwright = pytest.importorskip("playwright.sync_api")
sync_playwright, expect = playwright.sync_playwright, playwright.expect

from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


def test_dynamic_rows_click_undo_save_reload_and_export(station, tmp_path):
    root=Path(__file__).resolve().parents[1]
    if not (root/'node_modules/.bin/esbuild').exists():
        pytest.skip('Browser integration requires npm dependencies')
    facts=data();facts.update(confirmed=False,pumps=[],price_tiers=[])
    for i in range(18):
        facts['pumps'].append(dict(oil='92#',report_row_id=str(i),gross_liters=str(10+i),returned_liters='0'))
        facts['price_tiers'].append(dict(oil='92#',report_row_id=str(i),unit_price='5',net_liters=str(10+i)))
    FinancialFactService().save(station,'2026-09-30',facts,0,'合成浏览器数据')
    tanks=[dict(tank_no=i+1,oil='92#',closing_liters=100+i) for i in range(5)]
    ShiftWorkflowService().save_draft('2026-09-30',{'gun_rows':[],'tank_rows':tanks},station,0,reason='合成浏览器数据')
    entry=tmp_path/'browser-entry.js';bundle=tmp_path/'browser.js'
    entry.write_text(f"""
import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},getBusinessDate:()=> '2026-09-30',registerDraftGuard:()=>()=>{{}}}});
window.workbench=createApp(PreviewWorkbench).mount('#report-preview-app');
window.workbench.loadPreview('2026-09-30');
""")
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife',
                    '--alias:vue=vue/dist/vue.esm-bundler.js','--loader:.css=empty',
                    '--define:__VUE_OPTIONS_API__=true','--define:__VUE_PROD_DEVTOOLS__=false',
                    '--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],cwd=root,check=True,capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="report-preview-app"></div><script src="/browser.js"></script></body></html>'
    with TestClient(app) as client, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000})
        page.set_default_timeout(10000)
        errors=[];failed=[];writes=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route_request(route):
            request=route.request
            path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/browser.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            if request.method=='PUT':writes.append((path,response.status_code))
            if response.status_code>=400:failed.append((path,response.status_code,response.text))
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request)
        page.goto('http://127.0.0.1:18987/')
        page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click()
        def ready():
            page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.busy && !window.workbench.loading')
        def count(prices,stocks):
            ready()
            expect(page.locator('.report-paper')).to_have_count(1)
            expect(page.get_by_role('button',name='新增油品单价行',exact=True)).to_have_count(prices)
            expect(page.get_by_role('button',name='新增实体罐',exact=True)).to_have_count(stocks)
        def edit_tank(key,value):
            ready();page.locator(f'''td[data-cell-target*='"field":"{key}"']''').click()
            field=page.locator('.sheet-cell-input');field.fill(value);field.press('Enter');ready()
        count(18,5)
        initial_rows=page.locator('.report-paper-table tr').count()
        page.get_by_role('button',name='新增油品单价行',exact=True).nth(0).click();count(19,5)
        assert page.locator('.report-paper-table tr').count()==initial_rows+1
        page.get_by_role('button',name='新增实体罐',exact=True).nth(0).click();count(19,6)
        assert page.locator('.report-paper-table tr').count()==initial_rows+2
        edit_tank('tank.1.tank_no','9');edit_tank('tank.2.closing_liters','222')
        assert page.evaluate('window.workbench.tankRows[2].tank_no')==2
        page.get_by_role('button',name='删除第1行实体罐',exact=True).click();count(19,5)
        edit_tank('tank.1.closing_liters','333')
        assert page.evaluate('window.workbench.tankRows[1].tank_no')==2
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready()
        assert Decimal(page.locator('td[data-cell-target*=\'"field":"tank.1.closing_liters"\']').inner_text())==222
        page.get_by_role('button',name='撤销全部修改',exact=True).click();count(18,5)
        assert page.locator('.report-paper-table tr').count()==initial_rows
        page.get_by_role('button',name='新增油品单价行',exact=True).nth(0).click();count(19,5)
        page.get_by_role('button',name='新增实体罐',exact=True).nth(0).click();count(19,6)
        edit_tank('tank.1.closing_liters','123')
        before_writes=len(writes)
        page.get_by_role('button',name='保存修改',exact=True).click();ready()
        expect(page.get_by_text('第 2 行实体油罐编号需填写正整数',exact=False)).to_be_visible()
        assert len(writes)==before_writes
        assert page.evaluate('window.workbench.hasUnsaved')
        assert page.evaluate('window.workbench.tankRows[1].closing_liters')==123
        edit_tank('tank.1.tank_no','9');edit_tank('tank.2.closing_liters','222')
        page.get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy');count(19,6)
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click();count(19,6)
        assert page.locator('td[data-cell-target*=\'"field":"tank.1.tank_no"\']').inner_text()=='9'
        assert Decimal(page.locator('td[data-cell-target*=\'"field":"tank.1.closing_liters"\']').inner_text())==123
        assert Decimal(page.locator('td[data-cell-target*=\'"field":"tank.2.closing_liters"\']').inner_text())==222
        page.screenshot(path=str(tmp_path/'dynamic-expanded.png'),full_page=True)
        with page.expect_download() as download:
            page.get_by_role('button',name='下载预览版',exact=True).click()
        exported=tmp_path/'handover.xlsx';download.value.save_as(exported)
        from openpyxl import load_workbook
        book=load_workbook(exported);ws=book.active
        assert book.sheetnames==['油交接班表']
        assert ws['A41'].value==9 and ws['I42'].value==222
        assert sum(c.value=='交接班表' for row in ws for c in row)==1
        book.close()
        page.get_by_role('button',name='删除第2行油品单价行',exact=True).click();count(18,6)
        page.get_by_role('button',name='删除第2行实体罐',exact=True).click();count(18,5)
        page.get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click();count(18,5)
        assert page.locator('.report-paper-table tr').count()==initial_rows
        assert not errors,errors
        assert not failed,failed
        browser.close()
