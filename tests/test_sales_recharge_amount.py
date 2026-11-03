"""Sales recharge principal stays linked to receipts, independent of other gaps."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data


def sales_recharge(preview):
    sheet=preview['printable_sheets']['sales'][0]
    cells={c['address']:c for row in sheet['rows'] for c in row['cells']}
    row=next(c['address'][1:] for c in cells.values() if c['value']=='油充值金额')
    return cells[f'B{row}']


@pytest.mark.parametrize('amounts,expected', [(['1500','2500','45500','12200'],'61700'), (['0',None,None,None],'0'), ([None,None,None,None],None)])
def test_recharge_principal_preview_draft_and_export(station,amounts,expected):
    service=FinancialFactService();facts=data();facts['confirmed']=False
    facts['recharge_bonus_total']='680'
    facts['settlements']=[]
    for identifier,amount in zip(('cash','fuyou','yibao','transfer'),amounts):
        if identifier!='cash':
            service.save_channel(station,identifier,dict(label=identifier,kind='receipt',active=True,display_order=8,keywords=[]),0,'充值渠道')
        facts['settlements'].append(dict(channel_id=identifier,fuel_sales=None,non_oil_sales=None,recharge_principal=amount,recharge_bonus=None))
    saved=service.save(station,'2026-09-30',facts,0,'充值独立汇总')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    result=sales_recharge(preview)
    assert 'fact_target' not in result['descriptor']
    assert result['descriptor']['calculation']['operation']=='known_sum'
    assert all(ref.startswith('班结收款明细!') for ref in result['descriptor']['calculation']['refs'])
    assert result['value'] is None if expected is None else Decimal(str(result['value']))==Decimal(expected)
    # The display sum does not weaken financial readiness or persist blank zeroes.
    assert service.readiness(station,'2026-09-30')['metrics']['recharge_principal']['value'] is None
    assert service.view(station,'2026-09-30')['data']==saved['data']
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    path=next(f['path'] for f in generated['files'] if f['type']=='sales_daily')
    with_book=load_workbook(path,data_only=True);sheet=with_book['销售快报']
    row=next(r for r in range(1,sheet.max_row+1) if sheet[f'A{r}'].value=='油充值金额')
    value=sheet[f'B{row}'].value
    assert value is None if expected is None else Decimal(str(value))==Decimal(expected)
    assert sheet[f'B{row}'].number_format=='0.00'
    with_book.close()
    draft=saved['data'];draft['settlements'][0]['recharge_principal']='1501'
    changed=sales_recharge(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft))
    assert Decimal(str(changed['value']))==Decimal('1501')+sum(Decimal(v) for v in amounts[1:] if v is not None)


def test_recharge_principal_includes_hidden_receipt_and_preserves_member_consumption(station):
    service=FinancialFactService()
    service.save_channel(station,'free',dict(label='免单',kind='receipt',active=True,display_order=9,keywords=[]),0,'保留历史渠道')
    facts=data();facts['confirmed']=False
    facts['settlements'].append(dict(channel_id='free',fuel_sales=None,non_oil_sales=None,recharge_principal='5',recharge_bonus=None))
    saved=service.save(station,'2026-09-30',facts,0,'历史渠道充值')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    assert '免单' not in preview['payment']['customer_block']['headers']
    assert Decimal(str(sales_recharge(preview)['value']))==105
    assert saved['data']['settlements'][1]['fuel_sales']=='20'
