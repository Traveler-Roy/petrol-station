import json
from petrol_station_app import database
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station
from test_report_isolation_browser import edit, workbench, ready, switch, save
from test_saved_report_undo_browser import toolbar


def test_partial_source_edit_save_undo_reopen_and_isolation(workbench):
    page,site,requests,tmp=workbench
    with database.connect() as conn:
        row=conn.execute('SELECT r.id,r.payload_json FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?',(site,'2026-09-30')).fetchone()
        payload=json.loads(row['payload_json']);payload.update({'支付方式':'个人储值卡支付','优惠券优惠':'10'})
        conn.execute('UPDATE order_records SET payload_json=? WHERE id=?',(json.dumps(payload),row['id']));conn.commit()
    service=FinancialFactService();view=service.view(site,'2026-09-30');facts=view['data']
    facts['price_tiers'][0].pop('report_row_id',None)
    facts['price_tiers'][0].update(report_tier_id='source-row',report_channels={'cash':'0','member':'10','bank':'0','third_party':'0'})
    service.save(site,'2026-09-30',facts,view['revision'],'测试来源',system_update=True,report_scope='handover')
    original=service.view(site,'2026-09-30')['data']
    page.reload();ready(page);switch(page,'油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细').click()
    page.get_by_role('checkbox',name='选择第1行合并',exact=True).check()
    page.get_by_role('button',name='查看来源并合并',exact=True).click()
    dialog=page.get_by_role('dialog');dialog.wait_for(state='visible')
    dialog.get_by_label('支付方式',exact=True).select_option('个人储值卡支付')
    dialog.get_by_label('优惠类型',exact=True).select_option('优惠券优惠')
    dialog.get_by_role('button',name='选中全部筛选结果',exact=True).click()
    dialog.locator('input[aria-label^="移入升数 "]').fill('4')
    dialog.locator('input[aria-label^="采用升数 "]').fill('4.2')
    assert dialog.get_by_label('合并后IC卡销量',exact=True).input_value()=='4.2'
    dialog.get_by_label('合并后单价',exact=True).fill('7.79')
    dialog.get_by_label('IC卡单价',exact=True).fill('7.82')
    dialog.get_by_label('合并调整说明',exact=True).fill('按凭证核对')
    page.screenshot(path='/tmp/report-order-merge-wide.png')
    page.set_viewport_size({'width':600,'height':850})
    assert dialog.evaluate('(el)=>el.getBoundingClientRect().width<=window.innerWidth')
    page.screenshot(path='/tmp/report-order-merge-narrow.png')
    page.set_viewport_size({'width':1440,'height':1000})
    dialog.get_by_role('button',name='确认合并',exact=True).click();ready(page);save(page)
    result=service.view(site,'2026-09-30')['data']
    assert [(r['unit_price'],r['net_liters']) for r in result['price_tiers']]==[('7.79','4.2'),('10','6')]
    assert result['price_tiers'][0]['report_merge_adjustment']=={'taken':'4','adopted':'4.2','note':'按凭证核对'}
    assert result['price_tiers'][0]['report_channel_prices']=={'member':'7.82'}
    assert 'report_channel_prices' not in result['price_tiers'][1]
    assert result['settlements']==original['settlements']
    assert result['pumps']==original['pumps']
    assert [(r['unit_price'],r['net_liters']) for r in result['sales_price_rows']]==[('7.79','4.2'),('10','6')]
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    assert len(service.view(site,'2026-09-30')['data']['price_tiers'])==1
    toolbar(page,'恢复上一步修改').click();ready(page);save(page)
    page.reload();ready(page);switch(page,'油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细').click()
    page.get_by_role('checkbox',name='选择第1行合并',exact=True).check()
    page.get_by_role('button',name='查看来源并合并',exact=True).click();dialog.wait_for(state='visible')
    assert dialog.locator('input[aria-label^="移入升数 "]').count()==2
    dialog.get_by_label('来源价档').select_option(index=1)
    dialog.get_by_role('button',name='选中全部筛选结果').click()
    assert dialog.get_by_label('IC卡单价',exact=True).input_value()=='7.82'
    dialog.get_by_label('来源价档').select_option(index=0)
    assert sorted(dialog.locator('input[aria-label^="移入升数 "]').evaluate_all('(els)=>els.map(e=>e.value)'))==['4.2','6']
    dialog.get_by_role('button',name='取消',exact=True).click()
    with database.connect() as conn:
        after=conn.execute('SELECT payload_json FROM order_records WHERE id=?',(row['id'],)).fetchone()[0]
    assert json.loads(after)==payload


def test_source_read_race_does_not_open_a_stale_whole_row_dialog(workbench):
    from test_report_isolation_browser import edit
    from playwright.sync_api import expect
    page,site,requests,tmp=workbench
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    page.get_by_role('button',name='新增行',exact=True).click();ready(page)
    edit(page,'快报明细','B4','7.75');edit(page,'快报明细','C4','20')
    for n in (1,2):page.get_by_role('checkbox',name=f'选择第{n}行合并',exact=True).check()
    def source_response(route):
        page.evaluate("window.workbench.financialEditor.document={...window.workbench.financialEditor.document,sales_price_rows:window.workbench.financialEditor.document.sales_price_rows.map((r,i)=>i===0?{...r,net_liters:'11'}:r)}")
        route.fallback()
    page.route('**/report-order-sources',source_response)
    page.get_by_role('button',name='合并所选行',exact=True).click()
    expect(page.get_by_role('alert').filter(has_text='表格或站点已变化，请重新选择。')).to_be_visible()
    assert page.get_by_role('dialog').count()==0
    assert page.evaluate('window.workbench.financialEditor.document.sales_price_rows[0].net_liters')=='11'


def test_payment_filter_scope_matches_merge_entry_point(workbench):
    page, site, _, _ = workbench
    service = FinancialFactService()
    view = service.view(site, '2026-09-30')
    tiers = [('92#', '7.74', '10', '个人储值卡支付'), ('92#', '7.75', '20', '个人储值卡支付'),
             ('92#', '8.19', '30', '现金'), ('95#', '8.79', '40', '微信')]
    facts = view['data']
    facts['sales_price_rows'] = [
        dict(oil=oil, unit_price=price, net_liters=liters, report_tier_id=f'tier-{n}')
        for n, (oil, price, liters, _) in enumerate(tiers)
    ]
    service.save(site, '2026-09-30', facts, view['revision'], '合成测试价档', system_update=True)
    evidence = dict(binding='a' * 64, rows=[
        dict(id=f'{n+1:064x}', oil=oil, unit_price=price, liters=liters, payment_method=method,
             discounts={}, channel='cash' if method=='现金' else 'member')
        for n, (oil, price, liters, method) in enumerate(tiers)
    ])
    page.route('**/report-order-sources', lambda route: route.fulfill(json=evidence))
    page.reload(); ready(page); switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click(); ready(page)
    dialog = page.get_by_role('dialog')
    page.get_by_role('checkbox', name='选择第1行合并', exact=True).check()
    page.get_by_role('button', name='查看来源并合并', exact=True).click()
    dialog.wait_for(state='visible')
    methods = dialog.get_by_label('支付方式', exact=True)
    assert methods.locator('option').all_text_contents() == ['全部支付方式', '个人储值卡支付', '现金']
    assert dialog.locator('tbody tr').count() == 3
    dialog.get_by_role('button', name='取消', exact=True).click()

    page.get_by_role('checkbox', name='选择第2行合并', exact=True).check()
    page.get_by_role('button', name='合并所选行', exact=True).click()
    dialog.get_by_role('button', name='按来源订单选择', exact=True).click()
    assert methods.locator('option').all_text_contents() == ['全部支付方式', '个人储值卡支付']
    methods.select_option('个人储值卡支付')
    assert dialog.locator('tbody tr').count() == 2
    dialog.get_by_role('button', name='取消', exact=True).click()


def test_channel_prices_without_default_feed_quick_details(workbench):
    from decimal import Decimal
    page, site, _, _ = workbench
    service = FinancialFactService()
    day = '2026-09-30'
    before = service.view(site, day)
    draft = before['data']
    draft['price_tiers'].append(dict(oil='92#', unit_price='8', net_liters='10',
        report_tier_id='split-test', report_channels={'cash':'6','member':'4','bank':'0','third_party':'0'}))
    service.save(site, day, draft, before['revision'], '增加合成价档', report_scope='handover')
    page.reload()
    ready(page)
    switch(page, '油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细').click()
    page.get_by_role('checkbox', name='选择第1行合并', exact=True).check()
    page.get_by_role('checkbox', name='选择第2行合并', exact=True).check()
    page.get_by_role('button', name='合并所选行', exact=True).click()
    dialog = page.get_by_role('dialog')
    assert dialog.get_by_label('合并后单价', exact=True).input_value() == ''
    dialog.get_by_label('现金单价', exact=True).fill('7.8')
    dialog.get_by_label('IC卡单价', exact=True).fill('8.2')
    dialog.get_by_role('button', name='确认合并', exact=True).click()
    ready(page)
    save(page)
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    detail = page.locator('[data-sheet="快报明细"]')
    assert '自动跟随交接班价档' in detail.inner_text()
    assert Decimal(detail.locator('[data-address="B3"]').inner_text().strip()) == Decimal('8')
    assert Decimal(detail.locator('[data-address="C3"]').inner_text().strip()) == 20
    for address in ('B3', 'C3'):
        assert detail.locator(f'[data-address="{address}"].sheet-derived:not(.sheet-modified)').count() == 1
    page.reload()
    ready(page)
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    assert detail.locator('[data-address="C3"].sheet-derived').count() == 1
    edit(page, '快报明细', 'C3', '15')
    save(page)
    page.get_by_role('button', name='快报明细', exact=True).click()
    assert detail.locator('[data-address="C3"].sheet-modified:not(.sheet-derived)').count() == 1
    detail.get_by_role('button', name='改为跟随交接班价档', exact=True).click()
    ready(page)
    assert Decimal(detail.locator('[data-address="C3"]').inner_text().strip()) == 20
    save(page)
    assert service.view(site, day)['sales_follow_handover']


def test_weighted_price_and_channel_amounts_fit_in_visible_cells(workbench):
    from decimal import Decimal
    from pathlib import Path
    from openpyxl import load_workbook
    from petrol_station_app.report_application_service import ReportApplicationService

    page, station, _, tmp_path = workbench
    day = '2026-09-30'
    service = FinancialFactService()
    before = service.view(station, day)
    draft = before['data']
    price = '7.752992187221'
    draft['pumps'] = []
    draft['price_tiers'] = [{
        'oil': '92#', 'unit_price': price, 'net_liters': '8949.44',
        'report_channels': {'cash': '310.89', 'member': '6091.87', 'bank': '2104.63', 'third_party': '442.05'},
        'report_channel_prices': {'cash': '7.74', 'member': '7.75', 'bank': '7.76', 'third_party': '7.77'},
    }]
    service.save(station, day, draft, before['revision'], '合成金额排版测试', report_scope='handover')
    page.reload()
    page.add_style_tag(path=Path(__file__).resolve().parents[1] / 'src/petrol_station_app/static/payment-review.css')
    ready(page)
    switch(page, '油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细').click()
    tier = page.locator('[data-section="prices"] tbody tr').first
    assert tier.locator('.sheet-unit-price .sheet-cell-value').inner_text() == '7.75'
    amount = tier.locator('[data-address="K19"]')
    assert amount.locator('.sheet-cell-value').inner_text() == '16,331.93'
    assert amount.locator('.sheet-channel-price').inner_text() == '7.76 元/升'
    for width in (1440, 820):
        page.set_viewport_size({'width': width, 'height': 1000})
        amount.scroll_into_view_if_needed()
        assert amount.evaluate("""cell => {
            const lines = [...cell.querySelectorAll('.sheet-cell-value, .sheet-channel-price')];
            return lines.length === 2 && getComputedStyle(cell).textAlign === 'right' &&
                lines.every(line => {
                    const range = document.createRange();
                    range.selectNodeContents(line);
                    return range.getClientRects().length === 1 && line.scrollWidth <= line.clientWidth;
                }) && lines[0].getBoundingClientRect().bottom <= lines[1].getBoundingClientRect().top;
        }""")
        total_volume = page.locator('[data-section="prices"] .worksheet-total [data-address^="G"] > .sheet-cell-value')
        assert total_volume.evaluate("""label => {
            const range = document.createRange();
            range.selectNodeContents(label);
            return range.getClientRects().length === 1 &&
                range.getBoundingClientRect().width <= label.parentElement.clientWidth - 20;
        }""")
        page.screenshot(path=str(tmp_path / f'channel-prices-{width}.png'))
    assert service.view(station, day)['data']['price_tiers'][0]['unit_price'] == price

    page.get_by_role('button', name='打印预览', exact=True).click()
    printed = page.locator('[data-sheet="油交接班表"] [data-section="whole"]')
    assert printed.locator('[data-address="I19"] .sheet-cell-value').inner_text() == '7.75'
    print_amount = printed.locator('[data-address="K19"]')
    assert print_amount.locator('.sheet-cell-value').inner_text() == '16331.93'
    assert '7.76' not in print_amount.get_attribute('title')
    assert printed.locator('.sheet-channel-price').count() == 0
    page.get_by_role('button', name='数据核对', exact=True).click()
    assert amount.locator('.sheet-channel-price').inner_text() == '7.76 元/升'

    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    assert page.locator('[data-sheet="快报明细"] .sheet-unit-price').inner_text() == '7.75'
    output = ReportApplicationService().generate(station, day, 'preview', {}, None)
    with_path = next(file['path'] for file in output['files'] if file['type'] == 'shift_handover')
    wb = load_workbook(with_path, data_only=True)
    try:
        ws = wb['油交接班表']
        assert Decimal(str(ws['I19'].value)) == Decimal(price)
        assert ws['I19'].number_format == '0.00'
        assert Decimal(str(ws['K19'].value)) == Decimal('16331.93')
        assert all(ws[f'{col}19'].number_format == '0.00' for col in 'JKLM')
        assert all(ws[f'{col}19'].comment is None for col in 'JKLM')
    finally:
        wb.close()
