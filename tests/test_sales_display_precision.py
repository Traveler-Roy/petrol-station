"""Round presentation, retaining the financial values used by totals and edits."""
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.printable_report_sheets import base, put, serialize
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data


@pytest.mark.parametrize('value,expected', [
    ('7.5408', '7.54'), ('12.1199', '12.12'), ('7.545', '7.55'),
    ('0', '0.00'), (None, ''),
])
def test_tons_display_rounds_half_up_without_changing_value(value, expected):
    ws = Workbook().active
    ws.title = '销售快报'
    base(ws, '2026.6.25', 7, 3)
    put(ws, 'C3', {'value': value, 'format': 'tons'})
    cell = next(c for row in serialize(ws)['rows'] for c in row['cells'] if c['address'] == 'C3')
    assert cell['display'] == expected
    assert cell['descriptor']['value'] == value
    assert ws['C3'].number_format == '0.00'
    if value is not None:
        assert Decimal(str(ws['C3'].value)) == Decimal(value)


def test_sales_preview_and_export_round_totals_after_summing_full_values(station):
    facts = data()
    facts['pumps'] = [dict(oil=oil, gross_liters=volume, returned_liters='0', report_row_id=oil)
                      for oil, volume in [('92#', '10054.44'), ('95#', '5680.60'), ('0#', '381.52')]]
    facts['price_tiers'] = [dict(oil=p['oil'], unit_price='7.123456789012', net_liters=p['gross_liters'], report_row_id=p['oil']) for p in facts['pumps']]
    FinancialFactService().save(station, '2026-09-30', facts, 0, '合成精度核对')
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30')
    sheets = preview['printable_sheets']['sales']
    main = next(s for s in sheets if s['name'] == '销售快报')
    cells = {c['address']: c for r in main['rows'] for c in r['cells']}
    total_row = next(r['number'] for r in main['rows'] if any(c['value'] == '合计' for c in r['cells']))
    expected = {'C3': ('7.5408', '7.54'), 'C4': ('4.2605', '4.26'),
                'C5': ('0.3186', '0.32'), f'C{total_row}': ('12.1199', '12.12')}
    for address, (raw, display) in expected.items():
        assert Decimal(str(cells[address]['value'])) == Decimal(raw)
        assert cells[address]['display'] == display
    generated = ReportApplicationService().generate(station, '2026-09-30', 'preview', {}, None)
    book = load_workbook(next(f['path'] for f in generated['files'] if f['type'] == 'sales_daily'), data_only=True)
    quick = next(s for s in sheets if s['name'] == '快报明细')
    price = next(c for row in quick['rows'] for c in row['cells'] if c['address'] == 'B3')
    assert price['descriptor']['format'] == 'price'
    assert price['display'] == '7.123456789012'
    assert Decimal(str(book['快报明细']['B3'].value)) == Decimal('7.123456789012')
    assert book['快报明细']['B3'].number_format == '0.000000000000'
    for sheet in sheets:
        ws = book[sheet['name']]
        for row in sheet['rows']:
            for cell in row['cells']:
                if cell['descriptor'].get('format') not in ('tons', 'volume'):
                    continue
                exported = ws[cell['address']]
                assert exported.number_format == '0.00'
                if cell['value'] is None:
                    assert exported.value is None and cell['display'] == ''
                else:
                    assert Decimal(str(exported.value)) == Decimal(str(cell['value']))
    book.close()
