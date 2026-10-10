from decimal import Decimal
from pathlib import Path
from openpyxl import load_workbook
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data


def sheet_cells(sheet):
    return {c['address']:c for row in sheet['rows'] for c in row['cells']}


def test_negative_customer_difference_is_readonly_and_does_not_become_discount(station):
    draft=data()
    draft['settlements']=[dict(channel_id='cash',fuel_sales='100.52',non_oil_sales='0',recharge_principal='0',recharge_bonus='0')]
    draft.update(discount_amount='10',discount_source='独立优惠凭证')
    FinancialFactService().save(station,'2026-09-30',draft,0,'隔离验证')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheets=preview['printable_sheets']['payment'];main=sheet_cells(sheets[0]);evidence=sheet_cells(next(s for s in sheets if s['name']=='优惠核对明细'))
    assert Decimal(str(main['Q4']['value']))==Decimal('-.52')
    assert 'fact_target' not in main['Q4']['descriptor']
    assert Decimal(str(evidence['A3']['value']))==Decimal('10')
    assert evidence['A3']['descriptor']['fact_target']==dict(group='discount',field='discount_amount')
    assert evidence['C3']['value']=='独立优惠凭证'
    assert Decimal(str(evidence['E3']['value']))==Decimal('-10.52')
    assert main['A9']['style']['textAlign']=='left'
    assert main['A9']['style']['verticalAlign']=='top'
    assert main['A1']['colspan']==20
    assert main['T9']['colspan']==2
    assert len(sheets[0]['rows'])==11
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    book=load_workbook(Path(next(f['path'] for f in generated['files'] if f['type']=='payment_detail')),data_only=True)
    ws=book['班结收款明细']
    assert ws['Q4'].value==-.52
    assert ws.row_dimensions[3].height==50.1
    assert ws.column_dimensions['T'].width==28.4296875
    assert ws['A1'].font.sz==18
    assert 'A9:O11' in {str(r) for r in ws.merged_cells.ranges}
    assert 'T9:U9' in {str(r) for r in ws.merged_cells.ranges}
    assert book['优惠核对明细']['A3'].value==10
    book.close()
