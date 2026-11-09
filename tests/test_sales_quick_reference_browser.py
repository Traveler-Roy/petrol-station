"""Real upload/adoption UI keeps save history and other reports independent."""
from decimal import Decimal
from openpyxl import load_workbook
from playwright.sync_api import expect
import pytest

from petrol_station_app.financial_fact_service import FinancialFactService
from test_report_isolation_browser import station, workbench, ready, switch, save
from test_sales_quick_reference import customer_book


@pytest.mark.parametrize('workbench',[{'real_http':True}],indirect=True)
def test_customer_quick_cancel_adopt_save_undo_redo_reload_export(workbench):
    page,station,requests,tmp=workbench;service=FinancialFactService();day='2026-09-30'
    before=service.view(station,day)
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    file=tmp/'客户销售日报.xlsx';file.write_bytes(customer_book())
    upload=page.get_by_label('选择客户销售日报')
    page.evaluate('window.savedConfirm=window.confirm;window.confirm=()=>false')
    with page.expect_response(lambda r:r.url.endswith('/sales-reference/preview')) as response:upload.set_input_files(file)
    assert response.value.status==200;ready(page)
    page.wait_for_function('!window.workbench.financialEditor.actionBusy')
    assert requests==[] and service.view(station,day)['revision']==before['revision']
    assert not page.evaluate('Boolean(window.workbench.financialEditor.document.sales_reference)')
    page.evaluate('window.confirm=()=>true')
    upload.set_input_files(file)
    page.wait_for_function('Boolean(window.workbench.financialEditor.document.sales_reference)');ready(page)
    cell=lambda address:page.locator(f'[data-sheet="快报明细"] [data-address="{address}"]')
    expect(cell('E4')).to_have_text('8.50');expect(cell('H6')).to_have_text('1.51')
    save(page);assert requests[-1]['report_scope']=='sales'
    adopted=service.view(station,day)
    assert len(adopted['data']['sales_price_rows'])==3
    toolbar=page.locator('.preview-top-actions')
    toolbar.get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page);save(page)
    undone=service.view(station,day)
    for key in ('sales_reference','cumulative_before_92','traffic_92'):assert key not in undone['data']
    assert undone['data']['sales_price_rows']==before['data']['sales_price_rows']
    toolbar.get_by_role('button',name='恢复上一步修改',exact=True).click();ready(page);save(page)
    page.reload();ready(page);switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    expect(cell('H6')).to_have_text('1.51');expect(cell('G6')).to_have_text('4')
    with page.expect_download() as download:page.get_by_role('button',name='下载预览版',exact=True).click()
    output=tmp/'customer-quick.xlsx';download.value.save_as(output)
    book=load_workbook(output,data_only=True);ws=book['快报明细']
    assert Decimal(str(ws['C6'].value))==Decimal('12.3') and Decimal(str(ws['E6'].value))==Decimal('8.5')
    assert Decimal(str(ws['H6'].value))==Decimal('1.509225');book.close()
    final=service.view(station,day)
    for key in ('pumps','price_tiers','settlements'):assert final['data'][key]==before['data'][key]
    page.screenshot(path=str(tmp/'customer-quick-adopted.png'),full_page=True)
    page.evaluate('window.confirm=window.savedConfirm')


@pytest.mark.parametrize('workbench',[{'real_http':True}],indirect=True)
def test_wrong_date_file_leaves_current_sales_untouched(workbench):
    page,station,requests,tmp=workbench
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click();ready(page)
    before=page.evaluate('JSON.stringify(window.workbench.financialEditor.document)')
    file=tmp/'wrong-date.xlsx';file.write_bytes(customer_book('2026-09-29'))
    page.get_by_label('选择客户销售日报').set_input_files(file)
    expect(page.get_by_role('alert')).to_contain_text('与当前业务日')
    assert page.evaluate('JSON.stringify(window.workbench.financialEditor.document)')==before and requests==[]
