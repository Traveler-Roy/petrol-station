"""Non-oil receivables follow receipt details in preview and exported sheets."""
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data


def cells(preview):
    return {c['address']:c for row in preview['printable_sheets']['payment'][0]['rows'] for c in row['cells']}


@pytest.mark.parametrize('amounts,expected', [(['89.17','802.53'],'891.70'), (['0',None],'0'), ([None,None],None)])
def test_auto_non_oil_receivable_ignores_old_override_and_matches_export(station,amounts,expected):
    financial=FinancialFactService();facts=data();facts['confirmed']=False
    facts['payment_non_oil_receivable']='99999'
    for row,amount in zip(facts['settlements'],amounts):row['non_oil_sales']=amount
    saved=financial.save(station,'2026-09-30',facts,0,'收款汇总验证')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30');sheet=cells(preview)
    c=sheet['C6'];assert 'fact_target' not in c['descriptor']
    assert c['descriptor']['calculation']['operation']=='known_sum'
    assert saved['data']['payment_non_oil_receivable']=='99999'
    if expected is None:
        assert c['value'] is None
    else:
        assert Decimal(str(c['value']))==Decimal(expected)
        assert Decimal(str(sheet['Q6']['value']))==0
        assert Decimal(str(sheet['C8']['value']))==220+Decimal(expected)
    result=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    path=next(f['path'] for f in result['files'] if f['type']=='payment_detail')
    book=load_workbook(Path(path),data_only=True)
    value=book['班结收款明细']['C6'].value
    assert value is None if expected is None else Decimal(str(value))==Decimal(expected)
    assert book['班结收款明细']['C6'].comment is None
    book.close()


def test_custom_receipt_is_included_and_free_channel_is_hidden_without_data_deletion(station):
    financial=FinancialFactService()
    for identifier,label in [('shop_new','新增门店收款'),('free','免单')]:
        financial.save_channel(station,identifier,{'label':label,'kind':'receipt','active':True,'display_order':9,'keywords':[]},0,'来源列验证')
    facts=data();facts['confirmed']=False
    facts['settlements'][0]['non_oil_sales']='0.10'
    facts['settlements'][1]['non_oil_sales']='0.20'
    for identifier,amount in [('shop_new','891.40'),('free','0')]:
        facts['settlements'].append(dict(channel_id=identifier,non_oil_sales=amount,fuel_sales='0',recharge_principal='0',recharge_bonus='0'))
    saved=financial.save(station,'2026-09-30',facts,0,'保留渠道事实')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30');sheet=cells(preview)
    assert Decimal(str(sheet['C6']['value']))==Decimal('891.70')
    headers=preview['payment']['customer_block']['headers']
    assert '免单' not in headers and '新增门店收款' in headers
    target=next(c for c in sheet.values() if c['descriptor'].get('fact_target')=={'group':'settlements','field':'non_oil_sales','channel_id':'shop_new'})
    assert target['address'] in sheet['C6']['descriptor']['calculation']['refs']
    assert any(row['channel_id']=='free' for row in saved['data']['settlements'])
    assert any(channel['label']=='免单' for channel in financial.channels(station)['channels'])
    # Editing a receipt changes the automatic receivable, not the old override.
    draft=saved['data'];draft['settlements'][0]['non_oil_sales']='1.10'
    changed=cells(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft))
    assert Decimal(str(changed['C6']['value']))==Decimal('892.70')
    result=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    book=load_workbook(next(f['path'] for f in result['files'] if f['type']=='payment_detail'),data_only=True)
    assert '免单' not in [c.value for c in book['班结收款明细'][3]]
    book.close()
