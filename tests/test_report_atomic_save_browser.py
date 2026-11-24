from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, edit, switch, save

def test_lost_success_response_retries_same_receipt(workbench):
    page,site,requests,tmp=workbench
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click()
    edit(page,'快报明细','C3','20')
    bodies=[];client=TestClient(app)
    def intercept(route):
        r=route.request;bodies.append(r.post_data)
        if len(bodies)==1:
            response=client.post('/api/business-days/2026-09-30/report-save',content=r.post_data_buffer,headers=r.headers)
            assert response.status_code==200
            route.abort('failed')
        else:route.fallback()
    page.route('**/report-save',intercept)
    page.get_by_role('button',name='保存草稿',exact=True).click()
    page.wait_for_function("!window.workbench.busy && !window.workbench.hasUnsaved")
    assert len(bodies)==2 and bodies[0]==bodies[1]
    result=FinancialFactService().view(site,'2026-09-30')
    assert result['revision']==2 # fixture revision 1, only one new commit
    assert result['data']['sales_price_rows'][0]['net_liters']=='20'

def test_signature_and_tank_share_one_request(workbench):
    page,site,requests,tmp=workbench;switch(page,'油交接班表')
    page.get_by_role('button', name='油罐与签字', exact=True).click();ready(page)
    def field_edit(field,value):
        ready(page)
        target=page.locator('td[data-cell-target]').evaluate_all('(els)=>els.map(e=>({a:e.dataset.address,t:JSON.parse(e.dataset.cellTarget)}))')
        address=next(x['a'] for x in target if x['t'].get('field')==field)
        edit(page,'油交接班表',address,value)
    field_edit('signature.cashier','事务签字');field_edit('tank.0.opening_liters','123')
    batches=[]
    def record(route):
        batches.append(route.request.post_data_json);route.fallback()
    page.route('**/report-save',record);save(page)
    assert len(batches)==1
    assert [op['kind'] for op in batches[0]['operations']]==['supplement','shift']
    page.reload();ready(page);switch(page,'油交接班表')
    page.get_by_role('button', name='油罐与签字', exact=True).click();ready(page)
    assert '事务签字' in page.locator('.report-paper').inner_text()

def test_refresh_failure_is_reported_as_saved_and_draft_history_survives(workbench):
    page,site,requests,tmp=workbench
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click()
    edit(page,'快报明细','C3','20')
    page.route('**/report-preview',lambda route:route.fulfill(status=500,json={'detail':'模拟预览读取失败'}))
    save(page)
    assert page.evaluate('window.workbench.errorStage')=='reload'
    assert '服务器已确认保存成功' in page.evaluate('window.workbench.error')
    assert page.get_by_role('button',name='重试刷新',exact=True).is_enabled()
    assert FinancialFactService().view(site,'2026-09-30')['data']['sales_price_rows'][0]['net_liters']=='20'
    assert page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).is_enabled()

def test_independent_cash_button_saves_draft_and_cash_in_one_batch(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');page.get_by_role('button', name='价档明细', exact=True).click()
    edit(page,'油交接班表','I19','11')
    page.evaluate("window.workbench.shiftCashInput='12'")
    batches=[];legacy=[]
    def record(route):
        batches.append(route.request.post_data_json);route.fallback()
    page.route('**/report-save',record)
    page.route('**/supplements/return_oil',lambda route:(legacy.append(route.request.method),route.abort()))
    page.evaluate("window.workbench.saveHandoverRequirement('shift_cash')")
    ready(page)
    assert not legacy
    assert len(batches)==1
    assert any(op.get('category')=='return_oil' for op in batches[0]['operations'])
    assert FinancialFactService().view(site,'2026-09-30')['data']['price_tiers'][0]['unit_price']=='11'


def test_toolbar_includes_open_non_oil_form_with_payment_draft(workbench):
    page, site, requests, tmp = workbench
    switch(page, '班结收款明细')
    edit(page, '班结收款明细', 'J5', '8')
    page.evaluate("window.workbench.openNonOilEditor()")
    page.evaluate("window.workbench.nonOilAmounts['富友'] = '12.50'")
    batches = []

    def record(route):
        batches.append(route.request.post_data_json)
        route.fallback()

    page.route('**/report-save', record)
    save(page)
    assert len(batches) == 1 and batches[0]['report_scope'] == 'payment'
    supplement, financial = batches[0]['operations']
    assert supplement['category'] == 'non_oil'
    assert supplement['body']['data']['amounts']['富友'] == 12.5
    assert financial['kind'] == 'financial'
    assert page.evaluate("window.workbench.payload.supplements.non_oil.data.amounts['富友']") == 12.5
    assert FinancialFactService().view(site, '2026-09-30')['data']['payment_recharge_refund'] == '8'


def test_formal_report_confirmation_preserves_draft_then_saves(workbench):
    from petrol_station_app import database
    from petrol_station_app.report_batch_repository import ReportBatchRepository

    page, site, _, _ = workbench
    day = '2026-09-30'
    with database.connect() as connection:
        batch_id = ReportBatchRepository(connection).create_batch(
            ('existing', 'formal.xlsx', day, site, 'orders_and_shift', 1, 'reports/existing', day),
            status='valid', completed_at=day, report_mode='formal',
        )
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    edit(page, '快报明细', 'C3', '20')
    save_button = page.get_by_role('button', name='保存草稿', exact=True)
    confirmation = page.get_by_role('dialog', name='保存正式报表的修改？')
    save_button.click()
    confirmation.get_by_role('button', name='取消', exact=True).click()
    page.wait_for_function('!window.workbench.busy && window.workbench.hasUnsaved')
    assert FinancialFactService().view(site, day)['revision'] == 1
    assert not page.evaluate('window.workbench.error')

    save_button.click()
    confirmation.get_by_role('button', name='保存修改', exact=True).click()
    page.wait_for_function('!window.workbench.busy && !window.workbench.hasUnsaved')
    assert FinancialFactService().view(site, day)['data']['sales_price_rows'][0]['net_liters'] == '20'
    with database.connect() as connection:
        assert connection.execute('SELECT needs_regeneration FROM report_batches WHERE id=?', (batch_id,)).fetchone()[0] == 1
