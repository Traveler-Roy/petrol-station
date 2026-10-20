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
    draft.update(discount_amount='10',discount_source='独立优惠凭证',payment_note='第一行备注\n第二行说明')
    FinancialFactService().save(station,'2026-09-30',draft,0,'隔离验证')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheets=preview['printable_sheets']['payment'];main=sheet_cells(sheets[0])
    assert Decimal(str(main['Q4']['value']))==Decimal('-.52')
    assert 'fact_target' not in main['Q4']['descriptor']
    assert [s['name'] for s in sheets]==['班结收款明细']
    assert not any(r['action'] for r in sheets[0]['rows'])
    assert 'detail_action' not in main['J5']['descriptor']
    assert main['A9']['descriptor']['multiline']
    assert main['A9']['value']=='第一行备注\n第二行说明'
    saved=FinancialFactService().view(station,'2026-09-30')
    assert saved['data']['discount_amount']=='10'
    assert saved['data']['discount_source']=='独立优惠凭证'
    assert Decimal(saved['settlement']['metrics']['unexplained_difference']['value'])==Decimal('-10.52')
    assert main['A9']['style']['textAlign']=='left'
    assert main['A9']['style']['verticalAlign']=='top'
    assert main['A1']['colspan']==20
    assert main['T9']['colspan']==2
    assert len(sheets[0]['rows'])==11
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    book=load_workbook(Path(next(f['path'] for f in generated['files'] if f['type']=='payment_detail')),data_only=True)
    ws=book['班结收款明细']
    assert ws['Q4'].value==-.52
    assert ws.row_dimensions[3].height>=50.1  # Wrapped headers may expand the original height.
    assert ws.column_dimensions['T'].width==28.4296875
    assert ws['A1'].font.sz==18
    assert 'A9:O11' in {str(r) for r in ws.merged_cells.ranges}
    assert 'T9:U9' in {str(r) for r in ws.merged_cells.ranges}
    assert book.sheetnames==['班结收款明细']
    assert ws['A9'].value=='第一行备注\n第二行说明'
    assert ws['A9'].alignment.vertical=='top'
    assert ws['A9'].alignment.horizontal=='left'
    assert sum(r['height'] for r in sheets[0]['rows'][8:]) < sum(ws.row_dimensions[r].height for r in (9,10,11))
    book.close()
