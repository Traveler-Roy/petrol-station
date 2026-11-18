from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, save
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.fixed_tank_report import fixed_tank_rows


def change(page,value):
    page.evaluate('(v)=>window.workbench.applySheetLegacy("tank.1.opening_liters",v)',str(value));ready(page)


def click_save(page):
    page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click();ready(page)


def test_valid_old_other_day_and_old_layout_do_not_block_save(workbench):
    page,site,requests,tmp=workbench
    service=ShiftWorkflowService()
    service.save_draft('2026-09-29',{'tank_rows':[dict(tank_no=3,oil='0#',opening_liters=100)]},site,0,reason='旧日期合成数据')
    service.save_draft('2026-09-30',{'tank_rows':[dict(tank_no=3,oil='0#',opening_liters=100)]},site,0,reason='旧结构合成数据')
    page.reload();ready(page);switch(page,'油交接班表');change(page,555);save(page)
    saved=service.shift_queries.for_business_day('2026-09-30',site,'shift')
    assert next(r for r in saved['tank_rows'] if r['tank_no']==1 and r['oil']=='92#')['opening_liters']==555
    assert next(r for r in saved['tank_rows'] if r['tank_no']==3 and r['oil']=='0#')['opening_liters']==100


def test_missing_browser_random_uuid_saves_with_fallback(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');change(page,555)
    page.evaluate('Object.defineProperty(window.crypto,"randomUUID",{value:undefined,configurable:true})')
    click_save(page)
    error=page.evaluate('window.workbench.error')
    assert not error,error
    assert not page.evaluate('window.workbench.hasUnsaved')
    assert ShiftWorkflowService().shift_queries.for_business_day('2026-09-30',site,'shift')['tank_rows'][1]['opening_liters']==555


def test_unknown_save_result_is_resolved_before_new_save(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');change(page,555)
    def failure(route):route.fulfill(status=503,json={'detail':'合成临时服务失败'})
    page.route('**/report-save',failure)
    click_save(page)
    assert page.evaluate('window.workbench.reportStateLabel')=='保存结果待确认'
    page.unroute('**/report-save',failure)
    page.get_by_role('button',name='核对上次保存并重新读取',exact=True).click();ready(page)
    change(page,666);click_save(page)
    error=page.evaluate('window.workbench.error')
    assert not error,error
    assert not page.evaluate('window.workbench.hasPendingSave')
    assert ShiftWorkflowService().shift_queries.for_business_day('2026-09-30',site,'shift')['tank_rows'][1]['opening_liters']==666



def test_double_lost_success_recovery_does_not_duplicate_write(workbench):
    from fastapi.testclient import TestClient
    from petrol_station_app.app import app
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');change(page,555)
    client=TestClient(app);keys=[]
    def lost(route):
        r=route.request;keys.append(r.post_data_json['request_id'])
        response=client.post('/api/business-days/2026-09-30/report-save',content=r.post_data_buffer,headers=r.headers)
        assert response.status_code==200
        route.abort('failed')
    page.route('**/report-save',lost);click_save(page)
    assert len(keys)==2 and keys[0]==keys[1]
    service=ShiftWorkflowService()
    assert service.shift_queries.for_business_day('2026-09-30',site,'shift')['revision']==1
    page.unroute('**/report-save',lost)
    change(page,666)
    page.get_by_role('button',name='核对上次保存并重新读取',exact=True).click();ready(page)
    assert service.shift_queries.for_business_day('2026-09-30',site,'shift')['revision']==1
    assert page.evaluate('window.workbench.tankRows[1].opening_liters')==555
    change(page,666);save(page)
    assert service.shift_queries.for_business_day('2026-09-30',site,'shift')['revision']==2


def test_confirmation_response_loss_retries_same_receipt_then_allows_save(workbench):
    from fastapi.testclient import TestClient
    from petrol_station_app.app import app
    page,site,requests,tmp=workbench
    rows=fixed_tank_rows([])
    for row in rows:row.update(closing_total_height=100,closing_liters=1000)
    service=ShiftWorkflowService()
    service.save_draft('2026-09-30',{'tank_rows':rows,'fixed_tank_report':True},site,0,reason='合成交班读数')
    page.reload();ready(page);switch(page,'油交接班表')
    client=TestClient(app);keys=[]
    def lost(route):
        r=route.request;keys.append(r.headers.get('x-save-request'))
        if len(keys)==1:
            response=client.post('/api/shifts/2026-09-30/confirm-tank-closing',content=r.post_data_buffer,headers=r.headers)
            assert response.status_code==200
            route.abort('failed')
        else:route.fallback()
    page.get_by_role('button', name='油罐与签字', exact=True).click();ready(page)
    page.route('**/confirm-tank-closing',lost)
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert len(keys)==2 and keys[0] and keys[0]==keys[1]
    assert service.shift_queries.for_business_day('2026-09-30',site,'shift')['revision']==2
    change(page,555);save(page)
    assert service.shift_queries.for_business_day('2026-09-30',site,'shift')['revision']==3


def test_rejected_save_is_not_saved_and_preserves_draft(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');change(page,555)
    page.evaluate('window.rejectReportSave=true')
    click_save(page)
    assert page.evaluate('window.workbench.reportStateLabel')=='本次修改未保存'
    assert page.evaluate('window.workbench.hasUnsaved')
    assert not page.evaluate('window.workbench.hasPendingSave')


def test_previous_closing_read_failure_is_not_save_failure(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表')
    page.get_by_role('button', name='油罐与签字', exact=True).click();ready(page)
    page.route('**/previous-closing',lambda route:route.abort('failed'))
    page.get_by_role('button',name='读取前日交班',exact=True).click();ready(page)
    assert page.evaluate('window.workbench.reportStateLabel')=='前日交班读取失败'


def test_browser_exception_before_request_keeps_unsaved_status(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');change(page,555)
    page.evaluate('Object.defineProperty(window.crypto,"randomUUID",{value:()=>{throw new TypeError("模拟浏览器执行异常")},configurable:true})')
    click_save(page)
    assert page.evaluate('window.workbench.reportStateLabel')=='本次修改未保存'
    assert '浏览器执行或通信异常' in page.evaluate('window.workbench.error')
    assert page.evaluate('window.workbench.hasUnsaved')
    assert not page.evaluate('window.workbench.hasPendingSave')
