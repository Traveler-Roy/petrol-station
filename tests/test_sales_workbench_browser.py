"""Real editor adoption preserves report-scoped save/undo, no customer input."""
import json
from playwright.sync_api import expect
from petrol_station_app.sales_workbench_service import SalesWorkbenchService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_report_isolation_browser import station, workbench, ready, switch, save




import pytest

@pytest.mark.parametrize('workbench',[{'workbench_only':True}],indirect=True)
def test_standalone_save_report_undo_redo_and_reload(workbench):
    page,station,requests,tmp=workbench;day='2026-09-30';service=FinancialFactService()
    before=service.view(station,day)
    module=page.get_by_role('region',name='销售明细整理')
    module.get_by_role('button',name='使用这些分组，开始调整',exact=True).click()
    module.get_by_role('button',name='均价与更多调整',exact=True).click()
    module.get_by_role('button',name='采用金额÷升数 10.00',exact=True).click()
    module.get_by_role('button',name='保存进度',exact=True).click()
    expect(module.get_by_text('整理已保存，报表尚未改变。',exact=True)).to_be_visible()
    module.get_by_role('button',name='调整完成，选择报表',exact=True).click()
    module.get_by_role('button',name='保存整理并查看报表替换',exact=True).click()
    target=page.get_by_role('region',name='目标报表草稿')
    target.get_by_role('button',name='确认保存此报表',exact=True).click()
    expect(module.get_by_text('该报表已保存；另一张报表不变。',exact=True)).to_be_visible()
    assert 'sales_workbench_origin' in service.view(station,day)['data']
    target.get_by_role('button',name='撤销报表替换',exact=True).click()
    target.get_by_role('button',name='确认保存此报表',exact=True).click()
    page.wait_for_function('!window.workbench.busy')
    assert 'sales_workbench_origin' not in service.view(station,day)['data']
    target.get_by_role('button',name='恢复报表替换',exact=True).click()
    target.get_by_role('button',name='确认保存此报表',exact=True).click()
    page.wait_for_function('!window.workbench.busy')
    page.reload();page.wait_for_function('window.workbench?.server && !window.workbench.busy')
    assert len(SalesWorkbenchService().view(station,day)['document']['groups'])==1
    after=service.view(station,day)
    for key in ('pumps','price_tiers','settlements'):assert after['data'][key]==before['data'][key]
    page.screenshot(path=str(tmp/'standalone-workbench.png'),full_page=True)

@pytest.mark.parametrize('workbench',[{'workbench_only':True}],indirect=True)
def test_merge_groups_keeps_original_orders_and_adjustments(workbench):
    page,station,requests,tmp=workbench;svc=SalesWorkbenchService();day='2026-09-30'
    current=svc.view(station,day);doc=current['document']
    doc['groups']=[{'id':'original','oil':'92#','unit_price':'10','order_ids':[o['id'] for o in current['orders']],'adjustment':'0','note':''},
        {'id':'manual','oil':'92#','unit_price':'9','order_ids':[],'adjustment':'2','note':'人工补录'}]
    svc.save(station,day,doc,current['revision']);page.reload();page.wait_for_function('window.workbench?.server && !window.workbench.busy')
    module=page.get_by_role('region',name='销售明细整理',exact=True)
    module.get_by_label('选择分组 92# 10',exact=True).check();module.get_by_label('选择分组 92# 9',exact=True).check()
    page.evaluate("window.prompt=()=>'10'")
    module.get_by_role('button',name='合并选中分组',exact=True).click()
    assert page.evaluate('window.workbench.doc.groups.length')==1
    merged=page.evaluate('window.workbench.doc.groups[0]');assert merged['adjustment']=='2' and len(merged['order_ids'])==1
    assert '人工补录' in merged['note']
    module.get_by_role('button',name='撤销',exact=True).click()
    assert page.evaluate('window.workbench.doc.groups.length')==2
