from pathlib import Path
import pytest
from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, save
from petrol_station_app.shift_workflow_service import ShiftWorkflowService

@pytest.fixture(autouse=True)
def failing_summary_refresh(monkeypatch):
    original=Path.write_text
    def write(path,text,*args,**kwargs):
        if path.name=='entry.js':
            text=text.replace('Object.assign(PetrolAppBridge,{','Object.assign(PetrolAppBridge,{refreshBusinessDay:async()=>{if(window.failRefresh!==false)throw new TypeError("模拟保存后浏览器刷新异常")},')
        return original(path,text,*args,**kwargs)
    monkeypatch.setattr(Path,'write_text',write)

def test_successful_commit_refresh_failure_is_saved_and_retry_does_not_write(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表')
    page.evaluate('window.workbench.applySheetLegacy("tank.1.opening_liters","555")');ready(page)
    save(page)
    value=ShiftWorkflowService().shift_queries.for_business_day('2026-09-30',site,'shift')
    assert next(r for r in value['tank_rows'] if r['tank_no']==1 and r['oil']=='92#')['opening_liters']==555
    assert page.evaluate('window.workbench.reportStateLabel')=='修改已保存，但页面刷新失败'
    assert '服务器已确认保存成功' in page.evaluate('window.workbench.error')
    assert '模拟保存后浏览器刷新异常' in page.evaluate('window.workbench.error')
    # Export works in the actual browser, and commit/HTTP diagnostics share one ID.
    with page.expect_download() as pending_download:
        page.get_by_role('button',name='导出诊断信息',exact=True).click()
    import json
    snapshot=json.loads(Path(pending_download.value.path()).read_text())
    event=next(e for e in snapshot['events'] if e['outcome']=='COMMITTED_REFRESH_FAILED')
    assert event['request_id'] in page.evaluate('window.workbench.error')
    assert any(e['request_id']==event['request_id'] and e['outcome']=='response_received' for e in snapshot['events'])
    from petrol_station_app.paths import runtime_dir
    records=[json.loads(line) for line in (runtime_dir()/'request-diagnostics.jsonl').read_text().splitlines()]
    assert any(r['request_id']==event['request_id'] and r['status']==200 and r['route'].endswith('/report-save') for r in records)
    revision=value['revision']
    page.evaluate('window.failRefresh=false')
    page.get_by_role('button',name='重试刷新',exact=True).click();ready(page)
    assert not page.evaluate('window.workbench.error')
    assert ShiftWorkflowService().shift_queries.for_business_day('2026-09-30',site,'shift')['revision']==revision

