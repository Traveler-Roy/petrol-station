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
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


def assert_screen_border(locator, side):
    width = locator.evaluate("""(el, side) => {
        const viewport = el.closest('.report-paper-scroll');
        return parseFloat(getComputedStyle(el)[side]) * Number(getComputedStyle(viewport).zoom);
    }""", side)
    assert width == pytest.approx(1, abs=0.01)


def test_payment_note_edit_save_reload_and_export(station, tmp_path):
    root=Path(__file__).resolve().parents[1]
    if not (root/'node_modules/.bin/esbuild').exists():
        pytest.skip('Browser integration requires npm dependencies')
    facts=data();facts.update(confirmed=False,discount_amount='7',discount_source='已有凭证')
    facts['payment_non_oil_receivable']='999'
    facts['price_tiers'][0]['unit_price']='20'  # pump amount 200; paid orders 100
    service=FinancialFactService()
    service.save(station,'2026-09-30',facts,0,'合成浏览器数据')
    from test_financial_fact_service import refund
    service.save_refund(station,'2026-09-30',refund(station),0,'保留已有退款')
    before=service.view(station,'2026-09-30')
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
    # In the full app the global top bar occupies this space above the workbench.
    html='<html><head><link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/payment-review.css"></head><body><div style="height:var(--global-topbar-height)"></div><div id="report-preview-app"></div><script src="/browser.js"></script></body></html>'
    with TestClient(app) as client, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000})
        page.set_default_timeout(10000)
        errors=[];failed=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route_request(route):
            request=route.request
            path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/browser.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            if response.status_code>=400:failed.append((path,response.status_code,response.text))
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request)
        # Hold the initial report response so the loading state can be checked
        # independently of the API speed. A failed load has no download either.
        preview_route = '**/api/business-days/*/report-preview'
        pending = []
        page.route(preview_route, lambda route: pending.append(route))
        with page.expect_request(preview_route):
            page.goto('http://127.0.0.1:18987/')
        expect(page.locator('.report-preview-loading')).to_be_visible()
        expect(page.get_by_role('button', name='下载预览版', exact=True)).to_have_count(0)
        pending[0].fulfill(status=422, json={'detail':'测试预览读取失败'})
        expect(page.get_by_text('暂时无法显示预览', exact=True)).to_be_visible()
        expect(page.get_by_role('button', name='下载预览版', exact=True)).to_have_count(0)
        page.unroute(preview_route)
        page.get_by_role('button', name='重新读取', exact=True).click()
        page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='班结收款明细').click()
        def ready():
            page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.busy && !window.workbench.loading')
        ready()
        page.evaluate('window.scrollTo(0, 0)')
        toolbar = page.get_by_role('group', name='编辑和报表操作')
        expect(toolbar.get_by_role('button', name='变更记录', exact=True)).to_be_visible()
        toolbar.get_by_role('button', name='变更记录', exact=True).click()
        expect(page.locator('.sheet-review-panel')).to_be_visible()
        page.get_by_role('button', name='关闭详情', exact=True).click()
        inset = page.locator('.preview-navigation').evaluate('(el) => getComputedStyle(el).paddingLeft')
        expect(page.locator('.preview-workspace')).to_have_css('padding-left', inset)
        expect(page.locator('.payment-footer')).to_have_css('padding-left', inset)
        for report in ('班结收款明细', '销售日报', '油交接班表'):
            page.get_by_role('tab', name=report, exact=True).click()
            expect(page.get_by_role('tab', name=report, exact=True)).to_have_attribute('aria-selected', 'true')
            expect(page.get_by_role('heading', name=report, exact=True)).to_have_count(0)
            expect(page.locator('.preview-workspace')).to_have_css('border-top-width', '0px')
            cell = page.locator('.review-grid:visible tbody td').first
            assert_screen_border(cell, 'borderRightWidth')
            assert_screen_border(cell, 'borderBottomWidth')
            assert_screen_border(page.locator('.report-paper-scroll:visible').first, 'borderTopWidth')
        page.get_by_role('tab', name='班结收款明细', exact=True).click()
        scroll = page.get_by_role('region', name='班结收款明细表格')
        expect(page.get_by_role('button', name='向左查看', exact=True)).to_have_count(0)
        expect(page.get_by_role('button', name='向右查看更多渠道', exact=True)).to_have_count(0)
        assert float(scroll.locator('[data-address="C4"]').evaluate('el => parseFloat(getComputedStyle(el).fontSize)')) >= 19
        scroll.focus()
        scroll.press('ArrowRight')
        page.wait_for_function('document.querySelector(".payment-review-scroll").scrollLeft > 0')
        assert Decimal(page.locator('td[data-address="C4"]').inner_text())==100
        assert Decimal(page.locator('td[data-address="B4"]').inner_text())==10
        expect(page.locator('.report-paper')).to_have_count(1)
        expect(page.locator('.sheet-row-controls button')).to_have_count(0)
        expect(page.get_by_text('新增收款列',exact=True)).to_have_count(0)
        expect(page.get_by_text('渠道维护与退款待确认资料',exact=True)).to_have_count(0)
        expect(page.get_by_role('button',name='新增渠道',exact=True)).to_have_count(0)
        expect(page.locator('[data-sheet="优惠核对明细"], [data-sheet="充值卡退款明细"]')).to_have_count(0)
        assert page.evaluate('!("_refunds" in window.workbench.financialEditor.document)')
        # Record every animation frame: an equal final scroll offset alone can
        # hide a down/up jump during focus or a status-bar transition.
        for address in ('H5','A9'):
            target=page.locator(f'[data-address="{address}"]')
            target.evaluate("el=>el.scrollIntoView({block:'center',inline:'center'})")
            ready()
            page.wait_for_timeout(100)
            box=target.bounding_box()
            page.evaluate("""address=>{
                const cell=document.querySelector(`[data-address="${address}"]`);
                const scroller=cell.closest('.report-paper').querySelector('.report-paper-scroll');
                window.scrollFrames=[];window.trackingScroll=true;
                const sample=()=>{if(!window.trackingScroll)return;
                    const r=cell.getBoundingClientRect();
                    window.scrollFrames.push([window.scrollX,window.scrollY,scroller.scrollLeft,scroller.scrollTop,r.x,r.y]);
                    requestAnimationFrame(sample);};sample();
            }""",address)
            page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
            field=page.locator('.sheet-cell-input')
            expect(field).to_be_focused()
            assert not page.evaluate('window.workbench.hasUnsaved')
            original=field.input_value()
            field.fill('21' if address=='H5' else '临时备注')
            assert page.evaluate('window.workbench.hasUnsaved')
            field.fill(original)
            assert not page.evaluate('window.workbench.hasUnsaved')
            field.press('Escape')
            page.wait_for_timeout(100)
            frames=page.evaluate('window.trackingScroll=false;window.scrollFrames')
            assert len(frames)>1
            for frame in frames:
                assert all(abs(a-b)<=1 for a,b in zip(frame,frames[0])),(address,frames)
            assert not page.evaluate('window.workbench.hasUnsaved')
        note=page.get_by_role('button',name='编辑整表备注')
        expect(note).to_contain_text('请输入备注内容')
        assert note.evaluate('(el)=>getComputedStyle(el).backgroundColor')=='rgb(255, 255, 255)'
        assert note.bounding_box()['height']<140
        note.click()
        editor=page.get_by_role('textbox',name='整表备注')
        editor.fill('第一行备注');editor.press('Enter');editor.type('第二行说明')
        expect(editor).to_have_value('第一行备注\n第二行说明')
        editor.press('Control+Enter');ready()
        expect(note).to_have_text('第一行备注\n第二行说明')
        page.get_by_role('button',name='保存草稿',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='班结收款明细').click();ready()
        assert Decimal(page.locator('td[data-address="C4"]').inner_text())==100
        expect(note).to_have_text('第一行备注\n第二行说明')
        after=service.view(station,'2026-09-30')
        assert after['data']['payment_note']=='第一行备注\n第二行说明'
        assert after['data']['discount_amount']==before['data']['discount_amount']
        assert after['refunds']==before['refunds']
        assert after['settlement']['metrics']==before['settlement']['metrics']
        page.screenshot(path=str(tmp_path/'payment-notes.png'),full_page=True)
        assert Decimal(page.locator('td[data-address="C6"]').inner_text())==0
        page.locator('td[data-address="C6"]').click()
        expect(page.locator('.sheet-cell-input')).to_have_count(0)
        if page.get_by_role('button',name='关闭详情',exact=True).is_visible():
            page.get_by_role('button',name='关闭详情',exact=True).click()
        address=page.evaluate("window.workbench.payload.printable_sheets.payment[0].rows.flatMap(r=>r.cells).find(c=>c.descriptor.fact_target?.channel_id==='cash'&&c.descriptor.fact_target?.field==='non_oil_sales').address")
        page.locator(f'td[data-address="{address}"]').click()
        page.locator('.sheet-cell-input').fill('891.70');page.locator('.sheet-cell-input').press('Enter');ready()
        expect(page.locator('td[data-address="C6"]')).to_have_text('891.70')
        expect(page.locator('td[data-address="C8"]')).to_have_text('1,111.70')
        page.get_by_role('button',name='保存草稿',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='班结收款明细').click();ready()
        expect(page.locator('td[data-address="C6"]')).to_have_text('891.70')
        assert service.view(station,'2026-09-30')['data']['payment_non_oil_receivable']=='999'

        page.get_by_role('button',name='打印预览',exact=True).click()
        expect(page.locator('td[data-address="A9"]')).to_have_text('第一行备注\n第二行说明')
        expect(page.locator('td.sheet-editable')).to_have_count(0)
        assert_screen_border(page.locator('td[data-address="C4"]'), 'borderRightWidth')
        with page.expect_download() as download:
            page.get_by_role('button',name='下载预览版',exact=True).click()
        exported=tmp_path/'payment.xlsx';download.value.save_as(exported)
        from openpyxl import load_workbook
        book=load_workbook(exported);ws=book.active
        assert book.sheetnames==['班结收款明细']
        assert ws['C4'].value==100 and ws['B4'].value==10
        assert Decimal(str(ws['C6'].value))==Decimal('891.70')
        assert Decimal(str(ws['C8'].value))==Decimal('1111.70')
        assert ws['A9'].value=='第一行备注\n第二行说明'
        assert ws['A9'].alignment.vertical=='top' and ws['A9'].alignment.horizontal=='left'
        assert 'A9:O11' in {str(m) for m in ws.merged_cells.ranges}
        book.close()
        assert not errors,errors
        assert not failed,failed
        browser.close()
