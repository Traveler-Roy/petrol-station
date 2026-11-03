"""Real Vue clicks + real API, with synthetic data and no listening server."""
import json
from decimal import Decimal
import re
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
    # An old pump reading without a price-tier link must remain reviewable,
    # but must not create an extra table after the customer's signature row.
    facts['pumps'].append(dict(oil='95#',gross_liters='7.25',returned_liters='0.25'))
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
            expect(page.get_by_role('button',name='新增油品单价行',exact=True)).to_have_count(prices,timeout=10000)
            expect(page.get_by_role('button',name='新增实体罐',exact=True)).to_have_count(stocks,timeout=10000)
        def edit_tank(key,value):
            ready();page.locator(f'''td[data-cell-target*='"field":"{key}"']''').click()
            field=page.locator('.sheet-cell-input');field.fill(value);field.press('Enter');ready()
        count(18,5)
        signature_section=page.locator('.report-paper-section[data-section="tanks"]')
        signature_row=signature_section.locator('tr').last
        for label in ('交班班长：','接班班长：','收银员：','记账员：'):
            expect(signature_row).to_contain_text(label)
        review=page.locator('details.legacy-pump-review')
        expect(review).to_have_count(1)
        expect(review).not_to_have_attribute('open','')
        expect(review.locator('summary')).to_contain_text('历史泵码记录')
        review.locator('summary').click()
        old_pump=review.locator('input[data-pump-index="18"][data-pump-field="gross_liters"]')
        expect(old_pump).to_be_visible()
        expect(old_pump).to_have_value('7.25')
        review.locator('summary').click()
        for field,label,name in (
            ('handover_leader','交班班长：','张班长'),
            ('takeover_leader','接班班长：','李班长'),
            ('cashier','收银员：','王收银'),
            ('bookkeeper','记账员：','赵记账'),
        ):
            cell=signature_row.locator(f'''td[data-cell-target*='"field":"signature.{field}"']''')
            expect(cell).to_have_class(re.compile(r'\bsheet-editable\b'))
            expect(cell).not_to_have_class(re.compile(r'\bsheet-modified\b'))
            cell.click()
            field_input=page.locator('.sheet-cell-input')
            expect(field_input).to_be_focused()
            expect(cell).not_to_have_class(re.compile(r'\bsheet-modified\b'))
            field_input.fill(name)
            expect(cell).to_have_class(re.compile(r'\bsheet-modified\b'))
            field_input.press('Enter');ready()
            expect(cell).to_have_text(label+name)
        assert page.evaluate('window.workbench.hasUnsaved')
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        assert any('/supplements/report_signatures' in path and status==200 for path,status in writes),writes
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click();count(18,5)
        signature_row=page.locator('.report-paper-section[data-section="tanks"] tr').last
        for field,label,name in (
            ('handover_leader','交班班长：','张班长'),
            ('takeover_leader','接班班长：','李班长'),
            ('cashier','收银员：','王收银'),
            ('bookkeeper','记账员：','赵记账'),
        ):
            expect(signature_row.locator(f'''td[data-cell-target*='"field":"signature.{field}"']''')).to_have_text(label+name)
        cashier=signature_row.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')
        cashier.click();page.locator('.sheet-cell-input').fill('');page.locator('.sheet-cell-input').press('Enter');ready()
        expect(cashier).to_have_text('收银员：')
        # Clearing the name restores the system's initial blank value, even
        # though this is a new unsaved change relative to the last save.
        expect(cashier).not_to_have_class(re.compile(r'\bsheet-modified\b'))
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click();count(18,5)
        expect(page.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')).to_have_text('收银员：')
        sections=page.locator('.report-paper-section')
        expect(sections).to_have_count(3)
        for key,columns in (('guns',10),('prices',13),('tanks',10)):
            section=page.locator(f'.report-paper-section[data-section="{key}"]')
            expect(section).to_have_count(1)
            expect(section.locator('.report-paper-scroll')).to_have_count(1)
            expect(section.locator('.report-paper-table')).to_have_count(1)
            expect(section.locator('colgroup col')).to_have_count(columns+1)  # row controls + report columns
        price_rows=page.locator('.report-paper-section[data-section="prices"] tr').count()
        tank_rows=page.locator('.report-paper-section[data-section="tanks"] tr').count()
        page.set_viewport_size({'width':1000,'height':1000})
        scroll_positions=page.evaluate("""() => {
            const pick=key=>document.querySelector(`.report-paper-section[data-section="${key}"] .report-paper-scroll`);
            const guns=pick('guns'),prices=pick('prices'),tanks=pick('tanks');
            prices.scrollLeft=prices.scrollWidth;
            return {overflow:prices.scrollWidth>prices.clientWidth,prices:prices.scrollLeft,
                guns:guns.scrollLeft,tanks:tanks.scrollLeft,
                scrollbarAboveTanks:prices.getBoundingClientRect().bottom<=tanks.getBoundingClientRect().top};
        }""")
        assert scroll_positions['overflow'] and scroll_positions['prices']>0,scroll_positions
        assert scroll_positions['guns']==scroll_positions['tanks']==0,scroll_positions
        assert scroll_positions['scrollbarAboveTanks'],scroll_positions
        page.set_viewport_size({'width':1920,'height':1000})
        page.get_by_role('tab',name='销售日报').click();ready()
        sales=page.locator('.report-paper--sales[data-sheet="销售快报"]')
        expect(sales).to_be_visible()
        switcher=page.get_by_role('navigation',name='销售日报工作表')
        quick=switcher.get_by_role('button',name='销售快报')
        detail=switcher.get_by_role('button',name='快报明细')
        expect(quick).to_have_attribute('aria-pressed','true')
        expect(detail).to_have_attribute('aria-pressed','false')
        switch_style=switcher.evaluate("""nav=>{
            const [quick,detail]=nav.querySelectorAll('button');
            return {gap:detail.getBoundingClientRect().left-quick.getBoundingClientRect().right,
                active:getComputedStyle(quick).backgroundColor,inactive:getComputedStyle(detail).backgroundColor};
        }""")
        assert switch_style['gap']>=8,switch_style
        assert switch_style['active']!=switch_style['inactive'],switch_style
        detail.click()
        expect(detail).to_have_attribute('aria-pressed','true')
        expect(quick).to_have_attribute('aria-pressed','false')
        expect(page.locator('.report-paper[data-sheet="快报明细"]')).to_be_visible()
        expect(sales).to_be_hidden()
        quick.click()
        expect(quick).to_have_attribute('aria-pressed','true')
        expect(sales).to_be_visible()
        sales_width=sales.evaluate("""el=>{
            const scroll=el.querySelector('.report-paper-scroll');
            return {table:scroll.querySelector('table').getBoundingClientRect().width,
                available:scroll.clientWidth,font:parseFloat(getComputedStyle(el.querySelector('tbody tr:nth-child(3) td')).fontSize)};
        }""")
        assert sales_width['table']>=sales_width['available']*.85,sales_width
        assert sales_width['font']>=16,sales_width
        sales.screenshot(path=str(tmp_path/'sales-quick-wide.png'))
        sales_cell=sales.locator('td[data-address="F3"]')
        expect(sales_cell).to_have_class(re.compile(r'\bsheet-editable\b'))
        expect(sales_cell).not_to_have_class(re.compile(r'\bsheet-modified\b'))
        sales_cell.click()
        unchanged=page.locator('.sheet-cell-input')
        expect(unchanged).to_be_focused()
        expect(sales_cell).not_to_have_class(re.compile(r'\bsheet-modified\b'))
        writes_before_focus=len(writes)
        unchanged.press('Tab');ready()
        expect(sales_cell).not_to_have_class(re.compile(r'\bsheet-modified\b'))
        assert not page.evaluate('window.workbench.hasUnsaved')
        assert len(writes)==writes_before_focus
        page.get_by_role('tab',name='油交接班表').click();ready()
        tank_cell=page.locator('td[data-cell-target*=\'"field":"tank.0.closing_liters"\']')
        # This value was manually saved above; its system origin is blank.
        expect(tank_cell).to_have_class(re.compile(r'\bsheet-modified\b'))
        tank_cell.click()
        original=page.locator('.sheet-cell-input').input_value()
        page.locator('.sheet-cell-input').fill(str(Decimal(original)+1))
        expect(tank_cell).to_have_class(re.compile(r'\bsheet-modified\b'))
        page.locator('.sheet-cell-input').press('Enter');ready()
        expect(tank_cell).to_have_class(re.compile(r'\bsheet-modified\b'))
        assert page.evaluate('window.workbench.hasUnsaved')
        tank_cell.click()
        page.locator('.sheet-cell-input').fill(original)
        page.locator('.sheet-cell-input').press('Enter');ready()
        expect(tank_cell).to_have_class(re.compile(r'\bsheet-modified\b'))
        assert not page.evaluate('window.workbench.hasUnsaved')
        page.set_viewport_size({'width':1440,'height':1000})
        initial_rows=page.locator('.report-paper-table tr').count()
        page.get_by_role('button',name='新增油品单价行',exact=True).nth(0).click();count(19,5)
        assert page.locator('.report-paper-table tr').count()==initial_rows+1
        assert page.locator('.report-paper-section[data-section="prices"] tr').count()==price_rows+1
        assert page.locator('.report-paper-section[data-section="tanks"] tr').count()==tank_rows
        page.get_by_role('button',name='新增实体罐',exact=True).nth(0).click();count(19,6)
        assert page.locator('.report-paper-table tr').count()==initial_rows+2
        assert page.locator('.report-paper-section[data-section="prices"] tr').count()==price_rows+1
        assert page.locator('.report-paper-section[data-section="tanks"] tr').count()==tank_rows+1
        edit_tank('tank.1.tank_no','9');edit_tank('tank.2.closing_liters','222')
        assert page.evaluate('window.workbench.tankRows[2].tank_no')==2
        page.get_by_role('button',name='删除第1行实体罐',exact=True).click();count(19,5)
        edit_tank('tank.1.closing_liters','333')
        assert page.evaluate('window.workbench.tankRows[1].tank_no')==2
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready()
        assert Decimal(page.locator('td[data-cell-target*=\'"field":"tank.1.closing_liters"\']').inner_text())==222
        page.get_by_role('button',name='撤销全部修改',exact=True).click();count(18,5)
        assert page.locator('.report-paper-table tr').count()==initial_rows
        assert page.locator('.report-paper-section[data-section="prices"] tr').count()==price_rows
        assert page.locator('.report-paper-section[data-section="tanks"] tr').count()==tank_rows
        page.get_by_role('button',name='新增油品单价行',exact=True).nth(0).click();count(19,5)
        page.get_by_role('button',name='新增实体罐',exact=True).nth(0).click();count(19,6)
        edit_tank('tank.1.closing_liters','123')
        before_writes=len(writes)
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click();ready()
        expect(page.get_by_text('第 2 行实体油罐编号需填写正整数',exact=False)).to_be_visible()
        assert len(writes)==before_writes
        assert page.evaluate('window.workbench.hasUnsaved')
        assert page.evaluate('window.workbench.tankRows[1].closing_liters')==123
        edit_tank('tank.1.tank_no','9');edit_tank('tank.2.closing_liters','222')
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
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
        signature_values={str(cell.value) for row in ws for cell in row if cell.value is not None}
        assert {'交班班长：张班长','接班班长：李班长','收银员：','记账员：赵记账'} <= signature_values
        assert not any('历史泵码记录' in value for value in signature_values)
        book.close()
        page.get_by_role('button',name='删除第2行油品单价行',exact=True).click();count(18,6)
        page.get_by_role('button',name='删除第2行实体罐',exact=True).click();count(18,5)
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click();count(18,5)
        assert page.locator('.report-paper-table tr').count()==initial_rows
        review=page.locator('details.legacy-pump-review')
        expect(review).to_have_count(1)
        expect(review).not_to_have_attribute('open','')
        review.locator('summary').click()
        old_pump=review.locator('input[data-pump-index="18"][data-pump-field="gross_liters"]')
        old_pump.focus();old_pump.press('Tab');ready()
        assert not page.evaluate('window.workbench.hasUnsaved')
        old_pump.fill('8.25');old_pump.press('Tab');ready()
        assert page.evaluate('window.workbench.hasUnsaved')
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表').click();count(18,5)
        review=page.locator('details.legacy-pump-review')
        expect(review).not_to_have_attribute('open','')
        review.locator('summary').click()
        expect(review.locator('input[data-pump-index="18"][data-pump-field="gross_liters"]')).to_have_value('8.25')
        assert not errors,errors
        assert not failed,failed
        browser.close()
