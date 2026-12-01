"""Save checkpoints never erase editing history within an open report."""
import pytest
from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready as preview_ready, edit as edit_cell, switch as switch_report, save as save_report
from petrol_station_app.financial_fact_service import FinancialFactService


def toolbar(page,name):
    return page.locator('.preview-top-actions').get_by_role('button',name=name,exact=True)


def ready(page):
    preview_ready(page)
    page.wait_for_function('window.workbench.financialEditor?.baseline && !window.workbench.financialEditor.actionBusy')


def edit(page,sheet,address,value):
    ready(page)
    if sheet == '油交接班表' and address == 'I19':
        prices = page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='价档明细')
        if prices.is_visible():
            prices.click()
    edit_cell(page,sheet,address,value);ready(page)


def switch(page,name):
    switch_report(page,name);ready(page)


def save(page):
    save_report(page);ready(page)


def show_quick(page):
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)


def edit_current_quick_volume(page, value):
    # The previous-only tier can occupy C3 after changing the handover price.
    current = page.locator(
        '[data-sheet="快报明细"] [data-cell-target*=\'"group":"sales_price_rows"\'][data-cell-target*=\'"field":"net_liters"\']'
    )
    edit(page, '快报明细', current.get_attribute('data-address'), value)


def update_event(page):
    page.evaluate("window.dispatchEvent(new CustomEvent('petrol:business-day-changed',{detail:{businessDate:'2026-09-30'}}))")
    ready(page)
    page.wait_for_timeout(150);ready(page)


def test_save_refresh_undo_save_redo_save_preserve_sales_history(workbench):
    page,site,requests,tmp=workbench;service=FinancialFactService()
    show_quick(page);edit(page,'快报明细','C3','20');save(page)
    update_event(page);show_quick(page)
    assert toolbar(page,'撤销上一步修改').is_enabled()
    toolbar(page,'撤销上一步修改').click();ready(page)
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text().strip()=='10.00'
    assert toolbar(page,'恢复上一步修改').is_enabled()
    save(page);update_event(page);show_quick(page)
    assert service.view(site,'2026-09-30')['data']['sales_price_rows'][0]['net_liters']=='10'
    assert toolbar(page,'恢复上一步修改').is_enabled()
    toolbar(page,'恢复上一步修改').click();ready(page);save(page)
    assert service.view(site,'2026-09-30')['data']['sales_price_rows'][0]['net_liters']=='20'
    assert service.view(site,'2026-09-30')['data']['price_tiers'][0]['net_liters']=='10'


def test_saved_undo_histories_follow_their_own_report_across_switches(workbench):
    page,site,requests,tmp=workbench;service=FinancialFactService()
    switch(page,'油交接班表');edit(page,'油交接班表','I19','11');save(page)
    show_quick(page);edit_current_quick_volume(page,'15');save(page)
    switch(page,'油交接班表')
    assert toolbar(page,'撤销上一步修改').is_enabled()
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    data=service.view(site,'2026-09-30')['data']
    assert data['price_tiers'][0]['unit_price']=='10'
    assert data['sales_price_rows'][0]['net_liters']=='15'
    show_quick(page);toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    data=service.view(site,'2026-09-30')['data']
    assert data['sales_price_rows'][0]['net_liters']=='10'
    assert data['price_tiers'][0]['unit_price']=='10'


def test_save_keeps_redo_but_a_new_edit_starts_a_new_branch(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');edit(page,'油交接班表','I19','11');save(page)
    toolbar(page,'撤销上一步修改').click();ready(page)
    assert toolbar(page,'恢复上一步修改').is_enabled()
    edit(page,'油交接班表','I19','12')
    assert toolbar(page,'恢复上一步修改').is_disabled()
    save(page);update_event(page);switch(page,'油交接班表')
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    assert FinancialFactService().view(site,'2026-09-30')['data']['price_tiers'][0]['unit_price']=='10'


def test_payment_multiple_saved_steps_keyboard_and_active_input(workbench):
    page,site,requests,tmp=workbench;service=FinancialFactService()
    switch(page,'班结收款明细')
    target=page.locator('td[data-cell-target*=\'"channel_id":"cash"\'][data-cell-target*=\'"field":"non_oil_sales"\']')
    for value in ['40','60']:
        target.click();page.locator('.sheet-cell-input').fill(value)
        # Saving while the cell still owns an input must record that edit too.
        save(page)
    for expected in ['40','0']:
        toolbar(page,'撤销上一步修改').focus();page.keyboard.press('Control+z');ready(page)
        assert str(page.evaluate("window.workbench.financialEditor.document.settlements.find(r=>r.channel_id==='cash').non_oil_sales") or '')==expected
    toolbar(page,'恢复上一步修改').focus();page.keyboard.press('Control+y');ready(page);save(page);update_event(page)
    assert toolbar(page,'恢复上一步修改').is_enabled()
    toolbar(page,'恢复上一步修改').click();ready(page);save(page)
    cash=next(row for row in service.view(site,'2026-09-30')['data']['settlements'] if row['channel_id']=='cash')
    assert cash['non_oil_sales']=='60'


def test_saved_structural_edit_can_undo_redo_and_save(workbench):
    page,site,requests,tmp=workbench;service=FinancialFactService()
    show_quick(page)
    page.get_by_role('button',name='新增行',exact=True).click();ready(page)
    edit(page,'快报明细','B4','8.38');edit(page,'快报明细','C4','59.55');save(page)
    show_quick(page)
    page.get_by_role('checkbox',name='选择第1行合并',exact=True).check()
    page.get_by_role('button',name='删除所选',exact=True).click();ready(page);save(page)
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    assert len(service.view(site,'2026-09-30')['data']['sales_price_rows'])==2
    toolbar(page,'恢复上一步修改').click();ready(page);save(page)
    data=service.view(site,'2026-09-30')['data']
    assert len(data['sales_price_rows'])==1
    assert len(data['pumps'])==len(data['price_tiers'])==1


def test_failed_save_retains_history_and_context_changes_clear_it(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');edit(page,'油交接班表','I19','11');save(page)
    edit(page,'油交接班表','I19','12');page.evaluate('window.rejectReportSave=true')
    page.get_by_role('button',name='保存草稿',exact=True).click();ready(page)
    assert toolbar(page,'撤销上一步修改').is_enabled()
    toolbar(page,'撤销上一步修改').click();ready(page)
    assert page.locator('[data-sheet="油交接班表"] [data-address="I19"]').inner_text().strip()=='11.00'
    assert toolbar(page,'恢复上一步修改').is_enabled()
    page.evaluate('window.rejectReportSave=false;window.workbench.loadPreview("2026-09-29")');ready(page)
    assert toolbar(page,'撤销上一步修改').is_disabled()
    assert toolbar(page,'恢复上一步修改').is_disabled()
    page.evaluate('window.workbench.loadPreview("2026-09-30")');ready(page)
    assert toolbar(page,'撤销上一步修改').is_disabled()
    edit(page,'油交接班表','I19','13');save(page)
    assert toolbar(page,'撤销上一步修改').is_enabled()
    page.evaluate('window.dispatchEvent(new CustomEvent("petrol:station-changed"))')
    assert toolbar(page,'撤销上一步修改').is_disabled()
    assert toolbar(page,'恢复上一步修改').is_disabled()


@pytest.mark.parametrize('workbench',[{'today_mode':True}],indirect=True)
def test_today_workflow_reentry_restores_the_correct_report_history(workbench):
    page,site,requests,tmp=workbench
    switch(page,'油交接班表');edit(page,'油交接班表','I19','11');save(page)
    page.evaluate('window.dispatchEvent(new CustomEvent("petrol:today-handover-activate",{detail:{section:"price"}}))')
    page.wait_for_function('window.workbench.activeReport==="sales"');ready(page)
    page.get_by_role('button',name='快报明细',exact=True).click();edit_current_quick_volume(page,'15');save(page)
    page.evaluate('window.dispatchEvent(new CustomEvent("petrol:today-handover-activate",{detail:{section:"guns"}}))')
    page.wait_for_function('window.workbench.activeReport==="handover"');ready(page)
    toolbar(page,'撤销上一步修改').click();ready(page);save(page)
    data=FinancialFactService().view(site,'2026-09-30')['data']
    assert data['price_tiers'][0]['unit_price']=='10'
    assert data['sales_price_rows'][0]['net_liters']=='15'
