from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, edit, save
from petrol_station_app.fixed_tank_report import TANK_SLOTS


def test_fixed_tanks_readonly_columns_edit_save_undo_and_reopen(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');ready(page)
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='油罐与签字').click()
    section=page.locator('.report-paper-section[data-section="tanks"]')
    assert section.get_by_role('button',name='新增实体罐',exact=True).count()==0
    assert section.get_by_role('button',name='删除实体罐',exact=True).count()==0
    targets=section.locator('td[data-cell-target]').evaluate_all(
        '(els)=>els.map(e=>({a:e.dataset.address,t:JSON.parse(e.dataset.cellTarget)}))')
    fields=[x['t'].get('field','') for x in targets]
    assert not any(f.endswith(('.tank_no','.oil','.opening_water_height')) for f in fields)
    assert len([f for f in fields if f.endswith('.opening_liters')])==5
    address=next(x['a'] for x in targets if x['t'].get('field')=='tank.1.opening_liters')
    edit(page,'油交接班表',address,'123');save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click()
    ready(page);save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='恢复上一步修改',exact=True).click()
    ready(page);save(page)
    page.reload();ready(page);switch(page,'油交接班表')
    rows=page.evaluate('window.workbench.tankRows')
    assert [(r['tank_no'],r['oil']) for r in rows]==list(TANK_SLOTS)
    assert rows[1]['opening_liters']==123
    assert all(r['opening_water_height']==0 for r in rows)
