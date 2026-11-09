"""Compatibility for already saved beta.20 references; import is withdrawn."""
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from petrol_station_app.app import app
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.confirmed_report_history import confirmed_sales_history
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.sales_quick_reference import read_customer_quick
from petrol_station_app.settlement_calculator import FinancialValidationError
from test_financial_fact_service import station, data

DAY = '2026-09-30'
DENSITY = {'92#': '.75', '95#': '.75', '0#': '.835'}


def customer_book(day=DAY, *, broken_total=False, duplicate=False, blank=False):
    """Independent synthetic values, deliberately unlike original pump facts."""
    book=Workbook();summary=book.active;summary.title='销售快报'
    summary.append([f'合成站 {day} 销售日报'])
    summary.append(['品名','销量（升数）','销量（吨）','前日销量','增减情况','车流量','累计数量'])
    summary.append(['92#',12.3,.009225,8.5,3.8,4,1.509225])
    detail=book.create_sheet('快报明细')
    detail.append([day.replace('-','. ')]);detail.append(['项目',None,'今日销量/L','吨数/T','前日销量/L','较前日增减','车流量','累计吨数'])
    detail.append(['92#',6.51,None if blank else 5.1,None if blank else .003825,0,None,4,1.51])
    detail.append(['92#',6.61,0,0,8.5,-8.5])
    detail.append(['92#',6.71,7.2,.0054,0,7.2])
    if duplicate:detail.append(['92#',6.51,0,0,0,0])
    detail.append(['合计',None,99 if broken_total else None if blank else 12.3,None,None if blank else 8.5,None,4,1.51])
    if blank:summary['G3']=None
    output=BytesIO();book.save(output);return output.getvalue()


def parse(content=None, day=DAY):
    return read_customer_quick(content or customer_book(day), '客户销售日报.xlsx', day, DENSITY)


def cells(preview,name):
    sheet=next(s for s in preview['printable_sheets']['sales'] if s['name']==name)
    return {c['address']:c for row in sheet['rows'] for c in row['cells']}


def test_parser_reads_independent_rows_previous_snapshot_and_exact_base():
    result=parse();patch=result['patch']
    assert result['row_count']==3 and Decimal(result['current_liters'])==Decimal('12.3')
    assert patch['sales_price_rows'][1]['net_liters']=='0'
    assert patch['sales_price_rows'][1]['report_previous_volume']=='8.5'
    assert Decimal(patch['cumulative_before_92'])==Decimal('1.5')
    assert patch['traffic_92']=='4' and len(patch['sales_reference']['sha256'])==64


@pytest.mark.parametrize('kind',['date','duplicate','total','extension','corrupt','oversize'])
def test_parser_rejects_wrong_or_incomplete_reference(kind):
    content=customer_book('2026-09-29' if kind=='date' else DAY,duplicate=kind=='duplicate',broken_total=kind=='total')
    if kind=='corrupt':content=b'broken'
    if kind=='oversize':content=b'0'*(10*1024*1024+1)
    with pytest.raises(ValueError):
        read_customer_quick(content,'bad.csv' if kind=='extension' else 'book.xlsx',DAY,DENSITY)


def test_parser_retains_explicit_blank_instead_of_inventing_zero():
    result=parse(customer_book(blank=True))
    assert result['patch']['sales_price_rows'][0]['net_liters'] is None
    assert 'cumulative_before_92' not in result['patch']


@pytest.mark.parametrize('cell,value',[('D3',99),('G6',5)])
def test_reference_rejects_wrong_density_or_traffic_totals(cell,value):
    book=load_workbook(BytesIO(customer_book()));book['快报明细'][cell]=value
    output=BytesIO();book.save(output)
    with pytest.raises(ValueError):parse(output.getvalue())


def test_adopted_sales_preview_export_history_and_scope_remain_independent(station):
    service=FinancialFactService();initial=data();initial['confirmed']=False
    before=service.save(station,DAY,initial,0,'合成旧明细')
    previous=service.save(station,'2026-09-29',initial,0,'合成旧前日')
    draft={**deepcopy(before['data']),**parse()['patch']}
    saved=service.save(station,DAY,draft,before['revision'],'采用客户快报',report_scope='sales')
    for field in ('pumps','price_tiers','settlements'):assert saved['data'][field]==before['data'][field]
    assert saved['settlement']==before['settlement']
    assert service.view(station,'2026-09-29')['data']==previous['data']
    preview=BusinessDayApplicationService().report_preview(station,DAY)
    quick=cells(preview,'快报明细');main=cells(preview,'销售快报')
    assert len([c for c in quick.values() if c['address'].startswith('B') and c['value'] is not None])==3
    assert Decimal(str(quick['C6']['value']))==Decimal('12.3')
    assert Decimal(str(quick['E6']['value']))==Decimal('8.5')
    assert quick['H6']['display']=='1.51'
    assert Decimal(str(main['B3']['value']))==Decimal('12.3')
    assert main['G3']['display']=='1.51'
    history=confirmed_sales_history(station,DAY)
    assert history['cumulative_tons_by_oil']['92#']=='1.509225000000'
    result=ReportApplicationService().generate(station,DAY,'preview',{},None)
    book=load_workbook(next(f['path'] for f in result['files'] if f['type']=='sales_daily'),data_only=True)
    assert Decimal(str(book['快报明细']['C6'].value))==Decimal('12.3')
    assert Decimal(str(book['快报明细']['E6'].value))==Decimal('8.5')
    assert Decimal(str(book['快报明细']['H6'].value))==Decimal('1.509225')
    book.close()
    # A full sales snapshot restored by undo also restores field absence.
    undone=service.save(station,DAY,before['data'],saved['revision'],'撤销采用并保存',report_scope='sales')
    for field in ('sales_reference','cumulative_before_92','traffic_92'):assert field not in undone['data']
    assert undone['data']['sales_price_rows']==before['data']['sales_price_rows']
    redone=service.save(station,DAY,saved['data'],undone['revision'],'恢复采用并保存',report_scope='sales')
    assert redone['data']['sales_reference']==saved['data']['sales_reference']
    # A handover save cannot remove the adopted sales snapshot.
    wrong=deepcopy(redone['data']);wrong.pop('sales_reference');wrong['sales_price_rows']=[]
    last=service.save(station,DAY,wrong,redone['revision'],'交接班独立保存',report_scope='handover')
    assert last['data']['sales_reference']==saved['data']['sales_reference']
    assert last['data']['sales_price_rows']==saved['data']['sales_price_rows']


def test_customer_report_upload_is_not_an_input_endpoint(station):
    service=FinancialFactService();before=service.save(station,DAY,data(),0,'初始资料')
    client=TestClient(app);headers={'X-Station':quote(station)}
    response=client.post(f'/api/business-days/{DAY}/sales-reference/preview',headers=headers,
       files={'file':('customer.xlsx',customer_book(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
    # The SPA's static mount may answer 405 rather than 404 for an unknown POST.
    assert response.status_code in (404,405),response.text
    assert '/api/business-days/{business_date}/sales-reference/preview' not in app.openapi()['paths']
    after=service.view(station,DAY)
    assert after['revision']==before['revision'] and after['data']==before['data']
