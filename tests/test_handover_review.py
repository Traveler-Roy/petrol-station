from copy import deepcopy
from decimal import Decimal
import json
import pytest

from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.handover_review import annotate_handover_review
from test_daily_returns import prepare, confirm
from test_financial_fact_service import station


def prepare_cash(station):
    from petrol_station_app import database
    from petrol_station_app.daily_price_service import DailyPriceService
    from test_daily_prices import save
    from test_daily_returns import prices
    with database.connect() as connection:
        for row in connection.execute('SELECT id,payload_json FROM order_records').fetchall():
            payload = json.loads(row['payload_json']); payload['支付方式'] = '现金'
            connection.execute('UPDATE order_records SET payload_json=? WHERE id=?', (json.dumps(payload), row['id']))
    save(DailyPriceService(), station, prices())


def cells_and_rows(preview):
    sheet = preview['printable_sheets']['handover'][0]
    cells = {c['address']: c for row in sheet['rows'] for c in row['cells']}
    rows = [r for r in sheet['rows'] if (r.get('action') or {}).get('group') == 'price_tiers']
    total = next(r['number'] for r in sheet['rows'] if any(c['value'] == '合计' for c in r['cells']))
    return cells, rows, total


def test_channel_edits_preserve_returns_and_independent_net_with_persisted_derived_origins(station):
    prepare_cash(station); confirm(station, '2.5')
    service = BusinessDayApplicationService(); financial = FinancialFactService()
    view = financial.view(station, '2026-09-30')
    baseline = service.report_preview(station, '2026-09-30')
    before, rows, total = cells_and_rows(baseline)
    row = rows[0]['number']
    draft = deepcopy(view['data'])
    draft['price_tiers'][0]['report_channels'].update(cash='3', member='7')
    trial = service.report_preview(station, '2026-09-30', draft=draft)
    current, reviewed, _ = cells_and_rows(trial)
    for r in rows:
        for col in 'BCD':
            address = f"{col}{r['number']}"
            assert current[address]['value'] == before[address]['value']
    assert reviewed[0]['balance']['status'] == 'balanced'
    assert Decimal(current[f'J{row}']['value']) == 30
    assert Decimal(current[f'J{row}']['descriptor']['calculated_origin']) == 100
    assert Decimal(current[f'E{total}']['descriptor']['calculated_origin']) == 10
    assert Decimal(current[f'E{total}']['value']) == 3
    financial.save(station, '2026-09-30', draft, view['revision'], '修订渠道归属')
    saved, _, _ = cells_and_rows(service.report_preview(station, '2026-09-30'))
    assert saved[f'J{row}']['descriptor']['calculated_origin'] == current[f'J{row}']['descriptor']['calculated_origin']
    assert saved[f'J{row}']['value'] == current[f'J{row}']['value']
    # Leaving a single-channel correction incomplete does not rewrite quantity.
    draft['price_tiers'][0]['report_channels']['cash'] = '4'
    unbalanced, checks, _ = cells_and_rows(service.report_preview(station, '2026-09-30', draft=draft))
    assert checks[0]['balance']['status'] == 'mismatch'
    assert Decimal(checks[0]['balance']['delta']) == 1
    assert Decimal(unbalanced[f'D{row}']['value']) == 10
    assert Decimal(unbalanced[f'B{row}']['value']) == 10


def test_draft_return_columns_use_saved_return_step_when_metadata_is_omitted(station):
    prepare(station); confirm(station, '2.5')
    financial = FinancialFactService(); draft = financial.view(station, '2026-09-30')['data']
    for tier in draft['price_tiers']:
        tier.pop('report_returned_liters', None)
    draft.pop('return_oil_totals', None)
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30', draft=draft)
    cells, rows, total = cells_and_rows(preview)
    returned = next(r['number'] for r in rows if Decimal(cells[f"I{r['number']}"]['value']) == 11)
    assert Decimal(cells[f'C{returned}']['value']) == Decimal('2.5')
    assert Decimal(cells[f'B{returned}']['value']) == Decimal('2.5')
    assert Decimal(cells[f'C{total}']['value']) == Decimal('2.5')
    # Draft indices stay in input order after inserting an empty row. A preview
    # must never sort the rows while the cell editor still uses those indices.
    draft['price_tiers'].insert(1, {'oil':'92#','report_tier_id':'new','unit_price':None,'net_liters':None})
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30', draft=draft)
    cells, rows, _ = cells_and_rows(preview)
    assert cells[f"I{rows[1]['number']}"]['value'] is None
    assert Decimal(cells[f"I{rows[2]['number']}"]['value']) == 11
    draft['price_tiers'].pop()
    with pytest.raises(ValueError, match='回罐的原价档'):
        BusinessDayApplicationService().report_preview(station, '2026-09-30', draft=draft)


def test_balance_keeps_missing_distinct_from_zero_and_uses_decimal_precision():
    row = {'number': 19, 'action': {'group': 'price_tiers', 'index': 0}, 'cells': [
        {'address': col+'19', 'descriptor': {'value': value}}
        for col, value in zip('DEFGH', ['0.3', '0.1', '0.2', '0', '0'])]}
    sheet = {'rows': [row]}
    annotate_handover_review([sheet])
    assert row['balance']['status'] == 'balanced'
    row['cells'][-1]['descriptor']['value'] = None
    annotate_handover_review([sheet])
    assert row['balance']['status'] == 'balanced'
    assert Decimal(row['balance']['channel_total'])==Decimal('0.3')
    for cell in row['cells'][1:]:cell['descriptor']['value']=None
    annotate_handover_review([sheet])
    assert row['balance']['status']=='incomplete' and row['balance']['channel_total'] is None
