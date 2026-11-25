from pathlib import Path

from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, edit, save
from test_saved_report_undo_browser import toolbar
from petrol_station_app.financial_fact_service import FinancialFactService


def test_sales_merge_cancel_save_undo_redo_reopen(workbench):
    page,site,requests,tmp=workbench
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    page.locator('[data-section="details"]').get_by_role('button',name='新增行',exact=True).click();ready(page)
    edit(page,'快报明细','B4','7.75');edit(page,'快报明细','C4','20')
    before=page.evaluate('JSON.stringify(window.workbench.financialEditor.document)')
    for n in (1,2):page.get_by_role('checkbox',name=f'选择第{n}行合并',exact=True).check()
    page.get_by_role('button',name='合并所选行',exact=True).click()
    dialog=page.get_by_role('dialog');dialog.wait_for(state='visible')
    dialog.get_by_role('button',name='取消',exact=True).click()
    assert page.evaluate('JSON.stringify(window.workbench.financialEditor.document)')==before
    page.get_by_role('button',name='合并所选行',exact=True).click()
    dialog.get_by_label('合并后单价',exact=True).fill('7.74')
    dialog.get_by_role('button',name='确认合并',exact=True).click();ready(page)
    assert not dialog.count()
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text().strip()=='30.00'
    save(page)
    data=FinancialFactService().view(site,'2026-09-30')['data']
    assert len(data['sales_price_rows'])==1
    assert len(data['sales_price_rows'][0]['report_merge_sources'])==2
    assert data['price_tiers'][0]['net_liters']=='10'
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    assert len(FinancialFactService().view(site,'2026-09-30')['data']['sales_price_rows'])==2
    toolbar(page,'恢复上一步修改').click();ready(page);save(page)
    page.reload();ready(page);switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text().strip()=='30.00'


def test_handover_merge_channels_and_saved_isolation(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细').click()
    page.locator('[data-section="prices"]').get_by_role('button',name='新增行',exact=True).click();ready(page)
    # Existing UI creates a linked row. Fill its gross and return quantities.
    for address,value in [('B20','20'),('C20','0'),('I20','7.75'),('E20','0'),('F20','0'),('G20','20'),('H20','0')]:edit(page,'油交接班表',address,value)
    before=page.evaluate('JSON.stringify(window.workbench.financialEditor.document.settlements)')
    for n in (1,2):page.get_by_role('checkbox',name=f'选择第{n}行合并',exact=True).check()
    page.add_style_tag(path=Path(__file__).resolve().parents[1]/'src/petrol_station_app/static/payment-review.css')
    dock=page.locator('.payment-footer').get_by_role('group',name='价档合并操作栏',exact=True)
    for width,height in [(1440,1000),(600,850)]:
        page.set_viewport_size({'width':width,'height':height})
        page.evaluate('window.scrollTo(0,0)')
        top=dock.bounding_box()
        page.evaluate('window.scrollTo(0,document.documentElement.scrollHeight)')
        bottom=dock.bounding_box()
        assert abs(top['y']-bottom['y'])<1
        assert 0<=bottom['x'] and bottom['x']+bottom['width']<=width
        assert 0<=bottom['y'] and bottom['y']+bottom['height']<=height
        button=page.get_by_role('button',name='合并所选行',exact=True)
        assert button.is_enabled()
        assert button.evaluate('(el)=>{const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));}')
    page.screenshot(path='/tmp/report-merge-toolbar-narrow.png')
    before_scroll=page.evaluate('window.scrollY')
    page.get_by_role('button',name='合并所选行',exact=True).click();dialog=page.get_by_role('dialog')
    assert abs(page.evaluate('window.scrollY')-before_scroll)<1
    assert dialog.get_by_label('合并后现金销量',exact=True).input_value()=='4'
    page.add_style_tag(path=Path(__file__).resolve().parents[1]/'src/petrol_station_app/static/report-merge.css')
    page.set_viewport_size({'width':1440,'height':900})
    source, result = dialog.locator('.merge-before'), dialog.locator('.merge-after')
    assert result.bounding_box()['x'] >= source.bounding_box()['x'] + source.bounding_box()['width']
    assert dialog.locator('tfoot').inner_text().split() == ['合计', '30', '30']
    assert dialog.get_by_role('button',name='确认合并').is_disabled()
    page.screenshot(path='/tmp/report-merge-dialog-wide.png')
    page.set_viewport_size({'width':600,'height':850})
    page.screenshot(path='/tmp/report-merge-dialog-narrow.png')
    assert dialog.evaluate('(el)=>el.getBoundingClientRect().width<=window.innerWidth')
    assert result.bounding_box()['y'] >= source.bounding_box()['y'] + source.bounding_box()['height']
    assert dialog.get_by_role('button',name='取消',exact=True).evaluate('(el)=>{const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));}')
    page.set_viewport_size({'width':1440,'height':1000})
    dialog.get_by_label('合并后单价',exact=True).fill('7.74')
    dialog.get_by_label('合并后现金销量',exact=True).fill('3.99')
    dialog.get_by_label('合并后第三方销量',exact=True).fill('')
    assert '+0.01' in dialog.locator('.merge-balance').inner_text()
    dialog.get_by_label('现金单价',exact=True).fill('7.80')
    dialog.get_by_label('银行卡单价',exact=True).fill('8.01')
    dialog.get_by_role('button',name='确认合并',exact=True).click();ready(page);save(page)
    data=FinancialFactService().view(site,'2026-09-30')['data']
    assert len(data['price_tiers'])==1
    assert data['price_tiers'][0]['net_liters']=='30'
    assert data['price_tiers'][0]['report_channel_prices']=={'cash':'7.80','bank':'8.01'}
    assert data['price_tiers'][0]['report_channels']=={'cash':'3.99','member':'6','bank':'20','third_party':None}
    assert page.evaluate('JSON.stringify(window.workbench.financialEditor.document.settlements)')==before
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    assert len(FinancialFactService().view(site,'2026-09-30')['data']['price_tiers'])==2


def test_handover_tabs_and_merge_footer_on_long_price_table(workbench):
    from playwright.sync_api import expect
    page, site, _, _ = workbench
    service = FinancialFactService()
    view = service.view(site, '2026-09-30')
    facts = view['data']
    facts['price_tiers'].extend(
        {'oil': '92#', 'unit_price': f'8.{i:02}', 'net_liters': '1', 'report_tier_id': f'tier-{i}'}
        for i in range(40)
    )
    facts['price_tiers'][-1].update(unit_price='8.01',
        report_channels={'cash':'0.5','member':'0.5'},
        report_channel_prices={'cash':'8.01','member':'8.01'})
    service.save(site, '2026-09-30', facts, view['revision'], '长价档表', system_update=True)
    page.reload()
    ready(page)
    page.add_style_tag(path=Path(__file__).resolve().parents[1]/'src/petrol_station_app/static/payment-review.css')
    switch(page, '油交接班表')
    nav = page.get_by_role('navigation', name='交接班核对分区')
    sections = page.locator('[data-sheet="油交接班表"] [data-section]:visible')
    def visible_sections():
        return sections.evaluate_all('(nodes) => nodes.map(node => node.dataset.section)')
    assert visible_sections() == ['guns']
    nav.get_by_role('button', name='价档明细').click()
    assert visible_sections() == ['prices']
    assert '尾差' in sections.locator('.sheet-rounding-note').inner_text()

    def check_scroll_at_middle():
        viewport = sections.locator('.report-paper-scroll')
        viewport.locator('tbody tr').nth(20).evaluate("row => row.scrollIntoView({block:'center'})")
        slider = sections.get_by_role('slider', name='左右移动')
        assert slider.evaluate('el => {const r=el.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===el}')
        y = page.evaluate('window.scrollY')
        slider.press('End')
        assert viewport.evaluate('el => el.scrollLeft > 0 && el.scrollLeft + el.clientWidth >= el.scrollWidth - 1')
        assert page.evaluate('window.scrollY') == y
        viewport.evaluate('el => el.scrollLeft = 0')
        expect(slider).to_have_value('0')

    page.set_viewport_size({'width': 820, 'height': 720})
    check_scroll_at_middle()
    for i in (30, 31):
        page.get_by_role('checkbox', name=f'选择第{i}行合并', exact=True).check()
    footer = page.locator('.payment-footer')
    merge = footer.get_by_role('button', name='合并所选行', exact=True)
    for width in (1440, 600):
        page.set_viewport_size({'width': width, 'height': 720})
        page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
        assert page.evaluate('window.scrollY') > 500
        for button in (merge, footer.get_by_role('button', name='保存草稿')):
            assert button.evaluate('el => {const r = el.getBoundingClientRect(); return el.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2))}')
    merge.click()
    page.get_by_role('dialog').get_by_role('button', name='取消', exact=True).click()
    nav.get_by_role('button', name='油罐与签字').click()
    assert visible_sections() == ['tanks', 'signatures']
    assert not merge.is_visible()
    nav.get_by_role('button', name='价档明细').click()
    assert not page.get_by_role('checkbox', name='选择第30行合并', exact=True).is_checked()
    page.get_by_role('button', name='打印预览', exact=True).click()
    assert visible_sections() == ['whole']
    assert sections.locator('.sheet-rounding-note').count() == 0
    check_scroll_at_middle()


def test_sales_detail_shows_all_oils_and_prices_together(workbench):
    page, site, _, _ = workbench
    service = FinancialFactService()
    view = service.view(site, '2026-09-30')
    facts = view['data']
    oils = ['92#'] * 6 + ['95#'] * 2 + ['0#']
    facts['sales_price_rows'] = [
        {'oil': oil, 'unit_price': f'7.{80 + i}', 'net_liters': '10', 'report_tier_id': f'sales-{i}'}
        for i, oil in enumerate(oils)
    ]
    service.save(site, '2026-09-30', facts, view['revision'], '连续明细', system_update=True)
    page.reload()
    ready(page)
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    ready(page)
    detail = page.locator('[data-section="details"]:visible')
    assert detail.locator('table').count() == 1
    assert detail.get_by_role('button', name='查看更多明细').count() == 0
    tiers = detail.locator('tr[data-review-role="tier"]:visible')
    # The fixture also supplies a previous-day-only 92# price for comparison.
    assert tiers.locator('td:first-of-type').all_text_contents() == ['92#'] + oils
    assert tiers.get_by_role('checkbox').count() == len(oils)
    assert tiers.locator('[data-address="G3"]').get_attribute('rowspan') == '7'
    assert tiers.locator('[data-address="H3"]').get_attribute('rowspan') == '10'
    assert detail.locator('tr[data-review-role="total"] [data-address^="C"]').inner_text().strip() == '90.00'
    tiers.last.get_by_role('checkbox').check()
    edit(page, '快报明细', 'C12', '11')
    assert detail.locator('tr[data-review-role="total"] [data-address^="C"]').inner_text().strip() == '91.00'
