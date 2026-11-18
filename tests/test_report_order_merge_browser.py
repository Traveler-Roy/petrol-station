import json
from petrol_station_app import database
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, save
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
    service.save(site,'2026-09-30',facts,view['revision'],'测试来源',system_update=True)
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
    assert result['settlements']==original['settlements']
    assert result['pumps']==original['pumps']
    assert result['sales_price_rows']==original['sales_price_rows']
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    assert len(service.view(site,'2026-09-30')['data']['price_tiers'])==1
    toolbar(page,'恢复上一步修改').click();ready(page);save(page)
    page.reload();ready(page);switch(page,'油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细').click()
    page.get_by_role('checkbox',name='选择第1行合并',exact=True).check()
    page.get_by_role('button',name='查看来源并合并',exact=True).click();dialog.wait_for(state='visible')
    assert dialog.locator('input[aria-label^="移入升数 "]').count()==2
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
