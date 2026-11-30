"""Vue/API clicks exercise the same new readonly calculations as Excel."""
from copy import deepcopy
from decimal import Decimal

from test_financial_fact_service import station
from test_report_isolation_browser import workbench,ready,edit,switch,save
from test_report_comparison_gaps import row,physical_rows,fixed_receipts
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService


def test_reference_rows_cash_recharge_and_five_tanks_survive_save_undo(workbench):
    page,station,requests,tmp=workbench;service=FinancialFactService();day='2026-09-30'
    current=service.view(station,day);facts=deepcopy(current['data']);fixed_receipts(facts)
    facts['sales_price_rows']=[row(9,10,'today')];facts['payment_fuel_note']='原有备注'
    previous=deepcopy(facts);previous['sales_price_rows']=[row(8,7,'yesterday')]
    service.save(station,'2026-09-29',previous,0,'合成前日对比')
    saved=service.save(station,day,facts,current['revision'],'合成当前独立销售')
    shift=ShiftWorkflowService();shift.save_draft('2026-09-29',{'tank_rows':physical_rows()},station,0,reason='合成前日五罐')
    shift.save_draft(day,{'cash_actual':91.02},station,0,reason='合成实点现金')
    page.reload();ready(page);switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    from playwright.sync_api import expect
    def cell(name,address):return page.locator(f'[data-sheet="{name}"] [data-address="{address}"]')
    expect(page.get_by_role('button',name='新增行',exact=True)).to_have_count(1)
    # Previous price8 is inserted before current price9 while indices stay owned.
    expect(cell('快报明细','C3')).to_have_text('0.00');expect(cell('快报明细','E3')).to_have_text('7.00')
    assert cell('快报明细','C3').get_attribute('data-cell-target') is None
    assert cell('快报明细','E3').get_attribute('data-cell-target') is None
    switch(page,'班结收款明细')
    expect(cell('班结收款明细','U4')).to_have_text('11.02');expect(cell('班结收款明细','T4')).to_have_text('原有备注')
    edit(page,'班结收款明细','D4','90');expect(cell('班结收款明细','U4')).to_have_text('1.02')
    expect(cell('班结收款明细','P4')).to_have_text('110.00')
    save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page)
    expect(cell('班结收款明细','U4')).to_have_text('11.02');save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='恢复上一步修改',exact=True).click();ready(page)
    expect(cell('班结收款明细','U4')).to_have_text('1.02');save(page)
    edit(page,'班结收款明细','S4','');expect(cell('班结收款明细','U4')).to_have_text('')
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page)
    expect(cell('班结收款明细','U4')).to_have_text('1.02')
    edit(page,'班结收款明细','D5','150');save(page);switch(page,'销售日报')
    page.get_by_role('button',name='销售快报',exact=True).click();ready(page)
    expect(cell('销售快报','B5')).to_have_text('150.00')
    expect(cell('销售快报','D5').locator('.sheet-cell-value')).to_have_text('100.00')
    expect(cell('销售快报','E5').locator('.sheet-cell-value')).to_have_text('50.00')
    switch(page,'班结收款明细')
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page);save(page)
    switch(page,'销售日报');page.get_by_role('button',name='销售快报',exact=True).click();ready(page)
    expect(cell('销售快报','B5')).to_have_text('100.00')
    expect(cell('销售快报','E5').locator('.sheet-cell-value')).to_have_text('0.00')
    switch(page,'油交接班表')
    expect(page.get_by_role('button',name='新增实体罐',exact=True)).to_have_count(0)
    after=service.view(station,day)['data']
    assert after['sales_price_rows']==saved['data']['sales_price_rows'] and after['pumps']==saved['data']['pumps'] and after['price_tiers']==saved['data']['price_tiers']
    page.screenshot(path=str(tmp/'five-tanks.png'),full_page=True)
    switch(page,'班结收款明细');header=cell('班结收款明细','U2');header.scroll_into_view_if_needed()
    assert header.get_attribute('rowspan')=='2'
    for side in ['Top','Right','Bottom','Left']:assert float(header.evaluate('(el,side)=>parseFloat(getComputedStyle(el)["border"+side+"Width"])',side))>=1
    page.screenshot(path=str(tmp/'cash-difference.png'),full_page=True)
    page.reload();ready(page);switch(page,'班结收款明细')
    expect(cell('班结收款明细','U4')).to_have_text('1.02');expect(cell('班结收款明细','T4')).to_have_text('原有备注')
