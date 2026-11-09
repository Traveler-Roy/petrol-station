"""Import-only previous days remain references, never implicit saved facts."""
from decimal import Decimal
import json
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from petrol_station_app.database import connect
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.confirmed_report_history import confirmed_sales_history
from petrol_station_app.financial_fact_repository import FinancialFactRepository
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data
from station_client import provision_station

PREVIOUS = '2026-09-29'
DAY = '2026-09-30'


def prepare_orders(station):
    with connect() as connection:
        for day, quantity in [(PREVIOUS, '12.34'), (DAY, '10')]:
            row = connection.execute('''SELECT r.id,r.payload_json FROM order_records r
                JOIN business_days d ON d.id=r.business_day_id
                WHERE d.station_name=? AND d.business_date=?''', (station, day)).fetchone()
            payload = json.loads(row['payload_json'])
            payload.update({'油量(升)': quantity, '挂牌价(元/升)': '10', '本次优惠价(元/升)': '10', '实付金额': str(Decimal(quantity)*10)})
            connection.execute('UPDATE order_records SET payload_json=? WHERE id=?',
                               (json.dumps(payload), row['id']))


def seed_shift(station, returned=None, only_shift=False):
    with connect() as connection:
        day_id = FinancialFactRepository(connection).day(station, PREVIOUS)
        if only_shift:
            connection.execute('DELETE FROM order_records WHERE business_day_id=?', (day_id,))
        connection.execute('''INSERT INTO shift_report_imports(
            id,business_day_id,station_name,filename,file_hash,stored_path,created_at,gun_payload_json)
            VALUES (?,?,?,?,?,?,?,?)''', (uuid4().hex, day_id, station, 'synthetic.xlsx', uuid4().hex, '', 'synthetic',
                json.dumps({'guns': [{'oil': '92#', 'price': 10, 'start_volume': 0, 'end_volume': 20}]})))
    if returned is not None:
        supplement(station, 'return_oil', {'rows': [{'oil': '92#', 'liters': returned}]})


def supplement(station, category, payload):
    with connect() as connection:
        day_id = FinancialFactRepository(connection).day(station, PREVIOUS)
        connection.execute('''INSERT INTO manual_supplements(
            business_day_id,category,payload_json,created_at,updated_at) VALUES (?,?,?,?,?)''',
            (day_id, category, json.dumps(payload), 'synthetic', 'synthetic'))


def saved_rows():
    with connect() as connection:
        return {table: [tuple(row) for row in connection.execute('SELECT * FROM '+table)]
                for table in ('financial_day_facts', 'business_fact_revisions', 'manual_supplements', 'order_records')}


def cells(result, name):
    sheet = next(sheet for sheet in result['printable_sheets']['sales'] if sheet['name'] == name)
    return {cell['address']: cell for row in sheet['rows'] for cell in row['cells']}


@pytest.mark.parametrize('with_shift', [False, True])
def test_import_only_previous_quantity_does_not_require_saving_or_confirming(station, with_shift):
    prepare_orders(station)
    if with_shift:
        seed_shift(station)
    before = saved_rows()
    result = BusinessDayApplicationService().report_preview(station, DAY)
    assert Decimal(cells(result, '销售快报')['D3']['value']) == Decimal('12.34')
    assert '原始资料参考' in cells(result, '销售快报')['D3']['descriptor']['source']
    view = FinancialFactService().view(station, PREVIOUS)
    assert view['revision'] == 0 and view['data'] is None
    assert not view['report_confirmation']['saved_confirmed']
    assert saved_rows() == before


def test_order_only_detail_uses_same_oil_and_price_without_saving(station):
    prepare_orders(station)
    result = BusinessDayApplicationService().report_preview(station, DAY)
    assert Decimal(cells(result, '快报明细')['E3']['value']) == Decimal('12.34')
    assert FinancialFactService().view(station, PREVIOUS)['revision'] == 0


@pytest.mark.parametrize('returned, expected', [(None, None), ('2', Decimal('18'))])
def test_shift_only_history_does_not_guess_zero_return_or_widen_financial_days(station, returned, expected):
    seed_shift(station, returned=returned, only_shift=True)
    with connect() as connection:
        repository = FinancialFactRepository(connection)
        assert PREVIOUS not in repository.financial_days(station, DAY)
        assert PREVIOUS in repository.report_history_days(station, DAY)
    value = confirmed_sales_history(station, DAY)['previous_by_oil'].get('92#')
    assert (Decimal(value) if value is not None else None) == expected
    assert FinancialFactService().view(station, PREVIOUS)['data'] is None


def test_saved_quantities_and_independent_sales_override_import_references(station):
    prepare_orders(station)
    facts = data()
    facts.update(confirmed=False, sales_price_rows=[
        {'oil': '92#', 'unit_price': '10', 'net_liters': '3', 'report_tier_id': 'independent'}])
    facts['pumps'][0].update(gross_liters='8', returned_liters='1')
    facts['price_tiers'][0]['net_liters'] = '7'
    saved = FinancialFactService().save(station, PREVIOUS, facts, 0, '合成人工前日报表')
    before = saved_rows()
    result = BusinessDayApplicationService().report_preview(station, DAY)
    assert Decimal(cells(result, '销售快报')['D3']['value']) == 7
    assert Decimal(cells(result, '快报明细')['E3']['value']) == 3
    assert FinancialFactService().view(station, PREVIOUS)['revision'] == saved['revision']
    assert saved_rows() == before


@pytest.mark.parametrize('value', ['0', None])
def test_today_explicit_previous_zero_or_blank_stays_above_import_reference(station, value):
    prepare_orders(station)
    facts = data()
    facts.update(confirmed=False, sales_price_rows=[{'oil': '92#', 'unit_price': '10',
        'net_liters': '10', 'report_tier_id': 'today', 'report_previous_volume': value}])
    FinancialFactService().save(station, DAY, facts, 0, '合成手工前日值')
    result = BusinessDayApplicationService().report_preview(station, DAY)
    for name, address in [('销售快报', 'D3'), ('快报明细', 'E3')]:
        actual = cells(result, name)[address]['value']
        assert (Decimal(actual) if actual is not None else None) == (Decimal(0) if value == '0' else None)


def test_saved_empty_independent_sales_are_not_refilled_from_orders(station):
    prepare_orders(station)
    facts = data()
    facts.update(confirmed=False, sales_price_rows=[])
    FinancialFactService().save(station, PREVIOUS, facts, 0, '合成主动清空独立明细')
    assert confirmed_sales_history(station, DAY)['previous_price_tiers'] == []


def test_legacy_sales_supplement_without_new_financial_save_is_used(station):
    prepare_orders(station)
    supplement(station, 'price_detail', {'rows': [
        {'oil': '92#', 'unit_price': 10, 'today_volume': 3},
        {'oil': '92#', 'unit_price': 10, 'today_volume': 4}]})
    result = BusinessDayApplicationService().report_preview(station, DAY)
    assert Decimal(cells(result, '销售快报')['D3']['value']) == Decimal('12.34')
    assert Decimal(cells(result, '快报明细')['E3']['value']) == 7
    assert FinancialFactService().view(station, PREVIOUS)['revision'] == 0


def test_legacy_only_classified_day_can_supply_reference_without_orders(station):
    with connect() as connection:
        day_id = FinancialFactRepository(connection).day(station, PREVIOUS)
        connection.execute('DELETE FROM order_records WHERE business_day_id=?', (day_id,))
    supplement(station, 'classified_sales', {'confirmed': True, 'rows': [
        {'oil': '92#', 'unit_price': 10, 'walk_volume': 15, 'returned': 2, 'net_volume': 13}]})
    assert Decimal(confirmed_sales_history(station, DAY)['previous_by_oil']['92#']) == 13
    assert FinancialFactService().view(station, PREVIOUS)['data'] is None


def test_raw_reference_cannot_bridge_saved_cumulative_gap(station):
    prepare_orders(station)
    facts = data()
    facts.update(confirmed=False, cumulative_before_92='100')
    FinancialFactService().save(station, '2026-09-28', facts, 0, '合成早期累计基数', system_update=True)
    FinancialFactService().save(station, DAY, {**data(), 'confirmed': False}, 0, '合成当日保存')
    history = confirmed_sales_history(station, DAY)
    assert Decimal(history['previous_by_oil']['92#']) == Decimal('12.34')
    assert history['cumulative_before_tons_by_oil']['92#'] is None
    assert history['cumulative_tons_by_oil']['92#'] is None
    assert PREVIOUS in history['unavailable_days']


def test_missing_previous_day_does_not_use_older_import(station):
    prepare_orders(station)
    history = confirmed_sales_history(station, '2026-10-02')
    assert history['previous_by_oil'] == {} and history['previous_price_tiers'] == []


def test_other_station_previous_day_is_not_used(station):
    with connect() as connection:
        day_id = FinancialFactRepository(connection).day(station, PREVIOUS)
        connection.execute('DELETE FROM order_records WHERE business_day_id=?', (day_id,))
    other = '隔离其他站-'+uuid4().hex
    provision_station(other)
    FinancialFactService().save(other, PREVIOUS, {**data(), 'confirmed': False, 'settlements': []}, 0, '合成其他站', system_update=True)
    assert confirmed_sales_history(station, DAY)['previous_by_oil'] == {}


def test_ineffective_orders_are_not_adopted_as_previous_quantity(station):
    with connect() as connection:
        day_id = FinancialFactRepository(connection).day(station, PREVIOUS)
        row = connection.execute('SELECT id,payload_json FROM order_records WHERE business_day_id=?', (day_id,)).fetchone()
        payload = json.loads(row['payload_json'])
        payload['订单状态'] = '已退款'
        connection.execute('UPDATE order_records SET payload_json=? WHERE id=?', (json.dumps(payload), row['id']))
    history = confirmed_sales_history(station, DAY)
    assert history['previous_by_oil'] == {} and history['previous_price_tiers'] == []


def test_export_uses_same_import_only_previous_reference_as_preview(station):
    prepare_orders(station)
    before = saved_rows()
    generated = ReportApplicationService().generate(station, DAY, 'preview', {}, None)
    path = next(file['path'] for file in generated['files'] if file['type'] == 'sales_daily')
    workbook = load_workbook(path, data_only=True)
    assert Decimal(str(workbook['销售快报']['D3'].value)) == Decimal('12.34')
    assert Decimal(str(workbook['快报明细']['E3'].value)) == Decimal('12.34')
    workbook.close()
    assert saved_rows() == before
