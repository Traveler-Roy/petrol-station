from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data


def cells(preview):
    return {c['address']: c for r in preview['printable_sheets']['payment'][0]['rows'] for c in r['cells']}


def test_partial_sales_recalculate_without_filling_missing_or_claiming_confirmation(station):
    draft = data()
    draft['confirmed'] = False
    draft['settlements'][0]['non_oil_sales'] = None
    draft['settlements'][1]['fuel_sales'] = None
    before = deepcopy(draft)
    service = BusinessDayApplicationService()
    first = service.report_preview(station, '2026-09-30', draft=draft)
    first_cells = cells(first)
    assert Decimal(str(first_cells['P4']['value'])) == Decimal('80.0')
    assert Decimal(str(first_cells['P8']['value'])) == Decimal('200.0')
    assert 'fact_target' not in first_cells['P4']['descriptor']
    assert not first_cells['P4']['descriptor'].get('partial')
    assert Decimal(str(first_cells['Q4']['value']))==20
    assert first['fact_settlement']['metrics']['fuel_settlement']['value'] is None
    assert not first['fact_settlement']['can_generate']
    assert draft == before
    draft['settlements'][0]['fuel_sales'] = '90.52'
    second = cells(service.report_preview(station, '2026-09-30', draft=draft))
    assert Decimal(str(second['P4']['value'])) == Decimal('90.52')
    assert Decimal(str(second['P8']['value'])) == Decimal('210.52')
    # Explicit zero removes a missing entry; blank never becomes zero.
    draft['settlements'][1]['fuel_sales'] = '0'
    third = cells(service.report_preview(station, '2026-09-30', draft=draft))
    assert Decimal(str(third['P4']['value'])) == Decimal('90.52')
    assert Decimal(str(third['P8']['value'])) == Decimal('210.52')
    assert not third['P8']['descriptor'].get('partial')
    assert third['A8']['value'] == '合计'
    assert third['A9']['value'] is None
    assert third['A9']['descriptor']['placeholder'].startswith('备注（选填）')
    assert third['A9']['descriptor']['pending'] is False


def test_saved_partial_preview_matches_download_with_customer_recharge_total(station):
    draft = data()
    draft['confirmed'] = False
    draft['settlements'][0]['non_oil_sales'] = None
    FinancialFactService().save(station, '2026-09-30', draft, 0, '保存局部收款核对')
    preview = cells(BusinessDayApplicationService().report_preview(station, '2026-09-30'))
    assert Decimal(str(preview['P4']['value'])) == 100
    assert Decimal(str(preview['P5']['value'])) == 120
    assert Decimal(str(preview['P8']['value'])) == Decimal('220.0')
    generated = ReportApplicationService().generate(station, '2026-09-30', 'preview', {}, None)
    file = next(f for f in generated['files'] if f['type'] == 'payment_detail')
    book = load_workbook(Path(file['path']), data_only=True)
    sheet = book['班结收款明细']
    assert Decimal(str(sheet['P8'].value)) == Decimal(str(preview['P8']['value']))
    assert sheet['P8'].data_type == 'n'
    assert sheet['P8'].comment is None
    assert '*' not in sheet['P8'].number_format
    assert '缺项未计入' not in (sheet.oddFooter.left.text or '')
    assert '资料未完整' in sheet.oddFooter.right.text
    assert sheet['A9'].value is None  # Editor placeholder never enters the Excel.
    book.close()
