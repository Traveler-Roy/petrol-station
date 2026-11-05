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


def test_horizontal_scroll_stays_live_and_unchanged_cell_styles_are_not_rewritten(station, tmp_path):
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
        page.get_by_role('tab',name='班结收款明细',exact=True).click()
        scroll=page.locator('.report-paper-scroll').first
        assert scroll.evaluate('el=>el.scrollWidth>el.clientWidth')
        def receipt(channel):return page.locator('td[data-cell-target*=\'"channel_id":"'+channel+'"\'][data-cell-target*=\'"field":"non_oil_sales"\']')
        page.evaluate("""() => {
            window.tableStyleWrites=0;
            window.styleObserver=new MutationObserver(records=>{window.tableStyleWrites+=records.filter(r=>r.target.tagName==='TD').length;});
            window.styleObserver.observe(document.querySelector('.report-paper-table'),{attributes:true,attributeFilter:['style'],subtree:true});
        }""")
        edit(receipt('cash'),'40');next_request()
        scroll.evaluate('el=>el.scrollLeft=0')
        # Hold a scrollbar pointer while the server calculation returns. The
        # scroll events and wheel should stay usable without a layout swap.
        scroll.evaluate("""el=>{const r=el.getBoundingClientRect();el.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,clientX:r.left+80,clientY:r.bottom-3}));}""")
        assert page.evaluate('window.workbench.reportSheet.pointerActive')
        initial=page.evaluate('window.workbench.payload.printable_sheets.payment[0]')
        release()
        scroll.evaluate('el=>el.scrollLeft=180')
        page.wait_for_timeout(200)
        assert scroll.evaluate('el=>el.scrollLeft')==180
        assert page.evaluate('window.workbench.payload.printable_sheets.payment[0]')==initial
        scroll.evaluate('el=>el.scrollLeft=360')
        page.wait_for_timeout(40)
        assert scroll.evaluate('el=>el.scrollLeft')==360
        page.evaluate("window.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}))")
        page.wait_for_function('!window.workbench.reportSheet.scrolling')
        playwright.expect(page.locator('[data-sheet="班结收款明细"] [data-address="C6"]')).to_have_text('40.00')
        assert scroll.evaluate('el=>el.scrollLeft')==360
        # A second response can update the amounts without rewriting hundreds
        # of identical td style attributes.
        edit(receipt('member'),'60');next_request();release()
        page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.reportSheet.scrolling')
        playwright.expect(page.locator('[data-sheet="班结收款明细"] [data-address="C6"]')).to_have_text('100.00')
        writes=page.evaluate('window.tableStyleWrites')
        assert writes<10,writes
        scroll.hover();before=scroll.evaluate('el=>el.scrollLeft')
        page.mouse.wheel(-200,0)
        page.wait_for_function('(before)=>document.querySelector(".report-paper-scroll").scrollLeft<before',arg=before)
        confirmed=page.evaluate('window.workbench.financialEditor.document.confirmed')
        page.evaluate('window.workbench.financialEditor.document.confirmed=!window.workbench.financialEditor.document.confirmed')
        page.wait_for_timeout(50)
        page.get_by_role('button',name='撤销上一步修改',exact=True).click()
        # A report undo restores report-owned fields only. Shared confirmation
        # metadata neither creates an editing step nor gets overwritten.
        assert page.evaluate('window.workbench.financialEditor.document.confirmed')== (not confirmed)
        assert page.evaluate("window.workbench.financialEditor.document.settlements.find(r=>r.channel_id==='cash').non_oil_sales")=='40'
        assert page.evaluate("window.workbench.financialEditor.document.settlements.find(r=>r.channel_id==='member').non_oil_sales")=='0'
        # Release any coalesced checkbox/undo preview before saving.
        for _ in range(100):
            if held:release()
            if not page.evaluate('window.workbench.factPreviewBusy'):break
            page.wait_for_timeout(30)
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        assert Decimal(receipt('cash').inner_text())==40
        assert Decimal(receipt('member').inner_text())==0
        with page.expect_download() as downloaded:
            page.get_by_role('button',name='下载预览版',exact=True).click()
        target=tmp_path/'payment.xlsx';downloaded.value.save_as(target)
        from openpyxl import load_workbook
        book=load_workbook(target,data_only=True);assert book['班结收款明细']['C6'].value==40;book.close()
        page.locator('.report-paper-scroll').first.screenshot(path=str(tmp_path/'horizontal-scroll.png'))
        (tmp_path/'scroll-checks.json').write_text(json.dumps({'unchanged_td_style_writes':writes,'pointer_scroll_positions':[180,360],'saved_receipt_sum':100}))
        assert not errors,errors
        browser.close()
