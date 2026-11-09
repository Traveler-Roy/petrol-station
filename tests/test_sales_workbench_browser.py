"""Real editor adoption preserves report-scoped save/undo, no customer input."""
import json
from playwright.sync_api import expect
from petrol_station_app.sales_workbench_service import SalesWorkbenchService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_report_isolation_browser import station, workbench, ready, switch, save


def test_order_group_save_adopt_save_undo_redo(workbench):
    page,station,requests,tmp=workbench;service=FinancialFactService();day='2026-09-30'
    before=service.view(station,day)
    switch(page,'销售日报');page.get_by_role('button',name='销售明细整理',exact=True).click()
    module=page.get_by_role('region',name='销售明细整理')
    expect(module.get_by_text('原始订单（只读）',exact=True)).to_be_visible()
    module.get_by_role('button',name='选中全部筛选结果',exact=True).click()
    module.get_by_label('采用价位',exact=True).fill('9')
    module.get_by_role('button',name='合并／移入目标档',exact=True).click()
    module.get_by_role('button',name='保存整理',exact=True).click()
    expect(module.get_by_text('整理已保存，报表尚未改变。',exact=True)).to_be_visible()
    assert service.view(station,day)['revision']==before['revision']
    # Saving does not truncate module history or redo.
    module.get_by_role('button',name='撤销整理',exact=True).click()
    module.get_by_role('button',name='保存整理',exact=True).click()
    expect(module.get_by_text('整理已保存，报表尚未改变。',exact=True)).to_be_visible()
    assert SalesWorkbenchService().view(station,day)['document']['groups']==[]
    module.get_by_role('button',name='恢复整理',exact=True).click()
    module.get_by_role('button',name='保存整理',exact=True).click()
    expect(module.get_by_text('整理已保存，报表尚未改变。',exact=True)).to_be_visible()
    module.get_by_role('button',name='查看替换摘要并写入草稿',exact=True).click()
    expect(module).to_have_count(0);ready(page)
    assert service.view(station,day)['revision']==before['revision']
    save(page)
    after=service.view(station,day)
    assert after['data']['sales_price_rows'][0]['unit_price']=='9'
    for key in ('pumps','price_tiers','settlements'):assert after['data'][key]==before['data'][key]
    toolbar=page.locator('.preview-top-actions')
    toolbar.get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page);save(page)
    undone=service.view(station,day)
    assert undone['data']['sales_price_rows']==before['data']['sales_price_rows']
    toolbar.get_by_role('button',name='恢复上一步修改',exact=True).click();ready(page);save(page)
    assert service.view(station,day)['data']['sales_price_rows']==after['data']['sales_price_rows']
    page.screenshot(path=str(tmp/'sales-workbench-adoption.png'),full_page=True)


import pytest

@pytest.mark.parametrize('workbench',[{'workbench_only':True}],indirect=True)
def test_standalone_save_report_undo_redo_and_reload(workbench):
    page,station,requests,tmp=workbench;day='2026-09-30';service=FinancialFactService()
    before=service.view(station,day)
    module=page.get_by_role('region',name='销售明细整理')
    module.get_by_role('button',name='选中全部筛选结果',exact=True).click()
    # A draft can be grouped before picking a mean/price.
    module.get_by_role('button',name='合并／移入目标档',exact=True).click()
    module.get_by_role('button',name='核对与均价',exact=True).click()
    module.get_by_text('分组工具',exact=True).click()
    module.get_by_role('button',name='金额÷升数 10.00',exact=True).click()
    module.get_by_role('button',name='保存整理',exact=True).click()
    expect(module.get_by_text('整理已保存，报表尚未改变。',exact=True)).to_be_visible()
    module.get_by_role('button',name='查看替换摘要并写入草稿',exact=True).click()
    target=page.get_by_role('region',name='目标报表草稿')
    target.get_by_role('button',name='保存此报表',exact=True).click()
    expect(module.get_by_text('该报表已保存；另一张报表不变。',exact=True)).to_be_visible()
    assert 'sales_workbench_origin' in service.view(station,day)['data']
    target.get_by_role('button',name='撤销报表替换',exact=True).click()
    target.get_by_role('button',name='保存此报表',exact=True).click()
    page.wait_for_function('!window.workbench.busy')
    assert 'sales_workbench_origin' not in service.view(station,day)['data']
    target.get_by_role('button',name='恢复报表替换',exact=True).click()
    target.get_by_role('button',name='保存此报表',exact=True).click()
    page.wait_for_function('!window.workbench.busy')
    page.reload();page.wait_for_function('window.workbench?.server && !window.workbench.busy')
    assert len(SalesWorkbenchService().view(station,day)['document']['groups'])==1
    after=service.view(station,day)
    for key in ('pumps','price_tiers','settlements'):assert after['data'][key]==before['data'][key]
    page.screenshot(path=str(tmp/'standalone-workbench.png'),full_page=True)
