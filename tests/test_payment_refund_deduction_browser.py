"""Direct J5 editing uses the existing top save and report-local history."""
from copy import deepcopy
from test_financial_fact_service import station
from test_report_isolation_browser import workbench,ready,switch,save,edit
from test_payment_refund_deduction import synthetic_receipts
from petrol_station_app.financial_fact_service import FinancialFactService
from playwright.sync_api import expect


def test_refund_cell_save_undo_redo_blank_zero_reload(workbench):
    page,station,requests,tmp=workbench;service=FinancialFactService();day='2026-09-30'
    prior=service.view(station,day);facts=deepcopy(prior['data']);new=synthetic_receipts();facts['settlements']=new['settlements'];facts['recharge_bonus_total']='84'
    baseline=service.save(station,day,facts,prior['revision'],'合成客户净额收款')
    page.reload();ready(page);switch(page,'班结收款明细')
    cell=lambda sheet,address:page.locator(f'[data-sheet="{sheet}"] [data-address="{address}"]')
    cell('班结收款明细','J5').click();page.locator('.sheet-cell-input').fill('83')
    save(page)  # Include the still-active input in the top-toolbar save.
    expect(cell('班结收款明细','J5')).to_have_text('83.00');expect(cell('班结收款明细','P5')).to_have_text('7,134.00');expect(cell('班结收款明细','Q5')).to_have_text('0.00')
    assert requests[-1]['report_scope']=='payment'
    buttons=page.locator('.preview-top-actions')
    buttons.get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page);save(page)
    expect(cell('班结收款明细','P5')).to_have_text('7,051.00')
    buttons.get_by_role('button',name='恢复上一步修改',exact=True).click();ready(page);save(page)
    expect(cell('班结收款明细','P5')).to_have_text('7,134.00')
    switch(page,'销售日报');page.get_by_role('button',name='销售快报',exact=True).click();ready(page)
    expect(cell('销售快报','B5')).to_have_text('7,050.00')
    switch(page,'班结收款明细');edit(page,'班结收款明细','J5','');save(page)
    page.reload();ready(page);switch(page,'班结收款明细');expect(cell('班结收款明细','J5')).to_have_text('')
    edit(page,'班结收款明细','J5','0');save(page);page.reload();ready(page);switch(page,'班结收款明细');expect(cell('班结收款明细','J5')).to_have_text('0.00')
    edit(page,'班结收款明细','J5','83');save(page)
    page.get_by_text('更多', exact=True).click()
    with page.expect_download() as download:page.get_by_role('button',name='下载预览版',exact=True).click()
    p=tmp/'refund.xlsx';download.value.save_as(p)
    from openpyxl import load_workbook
    wb=load_workbook(p,data_only=True);ws=wb['班结收款明细'];assert ws['J5'].value==83 and ws['P5'].value==7134 and ws['Q5'].value==0;wb.close()
    after=service.view(station,day)
    assert after['refunds']==[]
    for key in ['pumps','price_tiers','sales_price_rows']:assert after['data'][key]==baseline['data'][key]
    page.screenshot(path=str(tmp/'refund-deduction.png'),full_page=True)
