from decimal import Decimal

import pytest
from openpyxl import load_workbook

from petrol_station_app.tank_report_arithmetic import tank_outflow
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from test_financial_fact_service import station, data


@pytest.mark.parametrize('opening,incoming,closing,expected', [
    (5952, None, 5570, '382'), (16461, '', 14594, '1867'),
    (20163, 200, 19106, '1257'), (28758, 0, 22125, '6633'),
    (28944, 0, 23159, '5785'), (0, None, 0, '0'),
    ('0.300000000001', '0.200000000002', '0.100000000001', '0.400000000002'),
    (0, 0, 10, '-10'), (None, 0, 10, None), (10, 0, '', None),
    (10, 'invalid', 5, None), (10, 'NaN', 5, None),
])
def test_original_formula_and_missing_readings(opening, incoming, closing, expected):
    result = tank_outflow(opening, incoming, closing)
    assert result == (Decimal(expected) if expected is not None else None)


def test_same_oil_tanks_compute_independently_and_export_matches_preview(station):
    # The original J=E+F-I excludes the separate transfer column. Never replace
    # it with an order-derived stock balance, even for multiple tanks per oil.
    tanks = [
        dict(tank_no=1, oil='92#', opening_liters=16461, closing_liters=14594, transfer_liters=500),
        dict(tank_no=2, oil='92#', opening_liters=20163, incoming_liters=200, closing_liters=19106),
        dict(tank_no=3, oil='0#', opening_liters=None, closing_liters=0),
        dict(tank_no=4, oil='95#', opening_liters=0, closing_liters=0),
    ]
    ShiftWorkflowService().save_draft('2026-09-30', {'tank_rows': tanks}, station, 0, reason='合成库存核对')
    FinancialFactService().save(station, '2026-09-30', data(), 0, '合成财务数据')
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30')
    sheet = preview['printable_sheets']['handover'][0]
    cells = {c['address']: c for row in sheet['rows'] for c in row['cells']}
    start = sheet['screen_sections'][2]['start']
    assert cells[f'J{start}']['value'].replace('\n', '') == '本班出油升数'
    for side in ('Top','Right','Bottom','Left'):
        assert cells[f'J{start}']['style']['border'+side] == '1px solid #000'
    expected = [1867, 1257, None, 0]
    rows = [row['number'] for row in sheet['rows'] if (row.get('action') or {}).get('group') == 'legacy-tank']
    assert len(rows) == len(expected)
    for row, value in zip(rows, expected):
        descriptor = cells[f'J{row}']['descriptor']
        assert descriptor.get('fact_target') is None and not descriptor.get('editable')
        assert descriptor['calculation'] == {'operation': 'tank_outflow', 'refs': [f'E{row}', f'F{row}', f'I{row}']}
        assert (Decimal(str(descriptor['value'])) if descriptor['value'] is not None else None) == value
    generated = ReportApplicationService().generate(station, '2026-09-30', 'preview', {}, None)
    path = next(item['path'] for item in generated['files'] if item['type'] == 'shift_handover')
    book = load_workbook(path, data_only=True)
    try:
        ws = book.active
        assert ws[f'J{start}'].value.replace('\n', '') == '本班出油升数'
        for side in ('top','right','bottom','left'):
            assert getattr(ws[f'J{start}'].border,side).style == 'thin'
        assert ws[f'J{start}'].alignment.wrap_text
        assert [ws[f'J{r}'].value for r in rows] == expected
    finally:
        book.close()
