from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, save
from test_confirmed_tank_opening import saved_closing, PREVIOUS


def test_read_previous_closing_is_one_undoable_edit_and_survives_save(workbench):
    page,station,requests,tmp=workbench
    service,saved=saved_closing(station)
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    switch(page,'油交接班表')
    # The already-open page is untouched until the user explicitly reads.
    assert page.evaluate('window.workbench.tankRows[1].opening_liters') is None
    page.get_by_role('button',name='读取前日交班',exact=True).click();ready(page)
    assert page.evaluate('window.workbench.tankRows.map(r=>r.opening_liters)')==[0,1000,2000,3000,4000]
    save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page)
    assert page.evaluate('window.workbench.tankRows.map(r=>r.opening_liters)')==[None]*5
    save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='恢复上一步修改',exact=True).click();ready(page)
    save(page)
    page.reload();ready(page);switch(page,'油交接班表')
    assert page.evaluate('window.workbench.tankRows.map(r=>r.opening_liters)')==[0,1000,2000,3000,4000]


def test_confirm_button_requires_saved_complete_closing(workbench):
    page,station,requests,tmp=workbench
    switch(page,'油交接班表')
    page.get_by_role('button',name='确认交班读数',exact=True).click();ready(page)
    assert '请先填写并保存' in page.evaluate('window.workbench.error')
    page.evaluate('''() => { for(let i=0;i<5;i++) {
        window.workbench.applySheetLegacy(`tank.${i}.closing_total_height`, String(i*100));
        window.workbench.applySheetLegacy(`tank.${i}.closing_liters`, String(i*1000));
    }}''');ready(page)
    page.get_by_role('button',name='确认交班读数',exact=True).click();ready(page)
    assert '请先保存修改' in page.evaluate('window.workbench.error')
    save(page)
    page.get_by_role('button',name='确认交班读数',exact=True).click();ready(page)
    assert '交班读数已确认' in page.evaluate('window.workbench.successNotice')
