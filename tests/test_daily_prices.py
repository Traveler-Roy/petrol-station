from copy import deepcopy
from decimal import Decimal
import json

import pytest

from petrol_station_app.daily_prices import allocate_prices, canonical_prices
from petrol_station_app.daily_price_service import DailyPriceService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.revision_service import RevisionConflictError
from petrol_station_app import database
from test_financial_fact_service import station, data


def config(*prices):
    return {'oils': [{'oil': '92#', 'prices': list(prices), 'listed_price': None}]}


def order(price, liters='1', method='现金', oil='92#', status='已支付', number=''):
    return {'订单号': number, '订单状态': status, '支付方式': method, '油号': oil,
            '实付金额': str(Decimal(price)*Decimal(liters)), '油量(升)': liters}


def test_fixed_price_uses_inclusive_one_cent_and_unrounded_order_ratio():
    result = allocate_prices([order('7.79'), order('7.81'), order('7.792'), order('7.811'),
                              order('7.799', '100.03'), order('7.80', status='已取消'),
                              order('7.80', status='已退款'), order('7.80', status='未知')],
                             config('7.80'))
    assert result['issues'] == []
    assert [(r['unit_price'], Decimal(r['net_liters'])) for r in result['price_tiers']] == [
        ('7.80', Decimal('103.03')), ('7.811', Decimal('1'))]
    result = allocate_prices([order('8.108'), order('8.10')], config('8.09', '8.11'))
    assert [r['unit_price'] for r in result['price_tiers']] == ['8.10', '8.11']
    assert '等距' in result['issues'][0]['message']


def test_unmatched_prices_keep_their_own_tier_but_same_price_combines_channels():
    cfg = config('7.80', '7.90')
    orders = [order('7.79', '2'), order('7.81', '3', '支付宝'),
              order('7.792', '9', '储值卡'), order('7.808', '13', '团油'),
              order('7.908', '4', '微信'), order('7.6123', '5', '银行卡'),
              order('7.6123', '6', '储值卡'), order('7.616', '7', '银行卡'),
              order('7.79', '8', oil='95#'), order('0', '1')]
    rows = {(r['oil'], r['unit_price']): r for r in allocate_prices(orders, cfg)['price_tiers']}
    assert rows['92#','7.80']['report_channels'] == {'cash':'2','member':'9','bank':'3','third_party':'13'}
    assert rows['92#','7.90']['report_channels']['bank'] == '4'
    assert rows['92#','7.6123']['net_liters'] == '11'
    assert rows['92#','7.616']['net_liters'] == '7'
    assert rows['95#','7.79']['net_liters'] == '8'
    assert rows['92#','0.00']['net_liters'] == '1'
    assert sum(Decimal(r['net_liters']) for r in rows.values()) == sum(Decimal(o['油量(升)']) for o in orders)


def test_list_price_is_for_returns_and_does_not_match_orders():
    prices = [str(Decimal('1')+Decimal(i)/10) for i in range(25)]
    cfg = config(*prices)
    cfg['oils'][0]['listed_price'] = '8.61'
    result = allocate_prices([order(p) for p in prices] + [order('8.60')], cfg)
    assert not result['issues'] and len(result['price_tiers']) == 26
    assert result['price_tiers'][-1]['unit_price'] == '8.60'


@pytest.mark.parametrize('prices', [['NaN'], ['Infinity'], ['-1'], ['0'], ['8.091'], ['8.09','8.090']])
def test_invalid_or_duplicate_prices_rejected(prices):
    with pytest.raises(ValueError): canonical_prices(config(*prices))


def test_bad_paid_orders_stay_visible_for_review():
    zero = order('8', number='zero'); zero['油量(升)'] = '0'
    result = allocate_prices([zero, order('8', method='未知', number='unknown'),
                              order('8', oil='95#', number='diesel')], config('8'))
    assert len(result['issues']) == 2
    assert result['price_tiers'][0]['net_liters'] == '1'
    assert result['price_tiers'][1]['unit_price'] is None
    assert result['price_tiers'][2]['oil'] == '95#'


def set_order_method(station):
    with database.connect() as c:
        for row in c.execute('SELECT id,payload_json FROM order_records').fetchall():
            payload=json.loads(row['payload_json']);payload['支付方式']='微信'
            c.execute('UPDATE order_records SET payload_json=? WHERE id=?', (json.dumps(payload),row['id']))


def save(service, station, cfg, apply=True, view=None):
    view = view or service.view(station,'2026-09-30')
    return service.save(station,'2026-09-30',cfg,view['revision'],view['financial_revision'],
                        view['source_bindings'],apply,'测试今日价格保存及重新生成')


def import_price_orders(station, tmp_path, orders):
    import pandas as pd
    from petrol_station_app.models import OrderWorkbook
    from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService

    day = '2026-09-30'
    fuel = pd.DataFrame([{**row, '支付时间': day + ' 10:00:00', '消单状态': '已消单',
                          '应付金额': row['实付金额']} for row in orders])
    workbook = OrderWorkbook('prices.xlsx', fuel, pd.DataFrame(), pd.DataFrame(), [])
    OrderImportWorkflowService().record('prices.xlsx', 'price-regression', tmp_path/'prices.xlsx',
                                        {day: workbook}, station)


def test_blank_fixed_prices_group_at_cents_in_reference_trial_and_save(station, tmp_path):
    import_price_orders(station, tmp_path, [order('7.801', '10', number='first'),
                                            order('7.804', '10', '微信', number='second'),
                                            order('7.804', '10', '现金', oil='95#', number='third')])
    day = '2026-09-30'
    prices = DailyPriceService()
    financial = FinancialFactService()
    expected = [('92#', '7.80', '20'), ('92#', '10.00', '10'), ('95#', '7.80', '10')]

    def summary(rows):
        return [(row['oil'], row['unit_price'], row['net_liters']) for row in rows]

    initial = financial.view(station, day)['reference_data']['price_tiers']
    trial = prices.view(station, day, config())
    assert summary(initial) == summary(trial['price_tiers']) == expected
    assert trial['price_tiers'][0]['report_channels'] == {'cash':'10','member':'0','bank':'10','third_party':'0'}
    assert summary(prices.view(station, day, config('7.50'))['price_tiers'])[-1] == expected[-1]
    save(prices, station, config())
    stored = financial.view(station, day)['data']['price_tiers']
    assert summary(stored) == expected
    assert len(stored[0]['report_order_allocations']) == 2


def test_too_many_price_tiers_is_reported_by_trial_before_save(station, tmp_path):
    from petrol_station_app.settlement_calculator import FinancialValidationError, MAX_REPORT_DETAIL_ROWS

    import_price_orders(station, tmp_path, [
        order(str(Decimal('8') + Decimal(i)/100000), '1000', number=f'order-{i}')
        for i in range(MAX_REPORT_DETAIL_ROWS + 1)
    ])
    service = DailyPriceService()
    cfg = config('7.80')
    before = service.view(station, '2026-09-30')
    trial = service.view(station, '2026-09-30', cfg)
    assert trial['generation_error'] == '本次生成 1002 个价档，超过 1000 行上限。请检查或补充固定优惠价后重新试算。'
    with pytest.raises(FinancialValidationError) as raised:
        save(service, station, cfg, view=before)
    assert str(raised.value) == trial['generation_error']
    after = service.view(station, '2026-09-30')
    assert (after['config'], after['revision'], after['financial_revision']) == (
        before['config'], before['revision'], before['financial_revision'])


def test_previous_channel_prices_fill_editor_without_mutating_saved_reports(station):
    from petrol_station_app.daily_prices import CHANNEL_PRICE_RULE
    from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService

    day = '2026-09-30'
    legacy = {'rule': CHANNEL_PRICE_RULE, 'oils': [
        {'oil': '92#', 'listed_price': None, 'channel_prices': {'cash': ['9.99'], 'bank': ['9.99', '10.01']}}
    ]}
    set_order_method(station)
    ManualSupplementWriteService().save(day, 'daily_prices', legacy, '', '测试旧版渠道价', station, 0)
    financial = FinancialFactService()
    original = financial.save(station, day, data(), 0, '测试已保存报表')
    service = DailyPriceService()
    view = service.view(station, day)
    assert view['from_channel_prices']
    assert view['config']['oils'][0]['prices'] == ['9.99', '10.01']
    assert service.view(station, '2026-10-01')['previous']['config'] == view['config']
    reopened = financial.view(station, day)
    assert reopened['data'] == original['data']
    assert reopened['source_binding_status'] == original['source_binding_status']
    with database.connect() as connection:
        stored = connection.execute("SELECT payload_json FROM manual_supplements WHERE category='daily_prices'").fetchone()
        assert json.loads(stored[0]) == legacy


def test_save_reopen_trial_is_readonly_and_manual_facts_preserved(station):
    set_order_method(station)
    financial=FinancialFactService(); original=data()
    original['payment_note']='保留原备注'
    financial.save(station,'2026-09-30',original,0,'原资料')
    service=DailyPriceService(); before=service.view(station,'2026-09-30')
    trial=service.view(station,'2026-09-30',config('10'))
    assert trial['price_tiers'][0]['report_channels']['bank']=='10'
    assert service.view(station,'2026-09-30')['config'] is None
    saved=save(service,station,config('10'),False)
    view=financial.view(station,'2026-09-30')
    assert view['data']['price_tiers']==original['price_tiers']
    assert view['source_binding_status']=='changed'
    assert saved['revision']==1
    with pytest.raises(RevisionConflictError): save(service,station,config('9.99'),True,before)
    applied=save(service,station,config('10'),True)
    view=financial.view(station,'2026-09-30')
    assert applied['financial_revision']==2
    assert view['data']['pumps']==original['pumps']
    assert view['data']['settlements']==original['settlements']
    assert view['data']['payment_note']=='保留原备注'
    assert view['data']['price_tiers'][0]['report_channels']['bank']=='10'
    assert view['data']['price_tiers'][0]['report_returned_liters'] is None
    assert not view['data']['confirmed']
    assert service.view(station,'2026-10-01')['previous']['business_date']=='2026-09-30'
    assert service.view(station,'2026-09-29')['config'] is None


def test_concurrent_financial_edit_and_failure_leave_config_unchanged(station,monkeypatch):
    set_order_method(station)
    service=DailyPriceService(); before=service.view(station,'2026-09-30')
    FinancialFactService().save(station,'2026-09-30',data(),0,'并发窗口')
    with pytest.raises(RevisionConflictError): save(service,station,config('10'),True,before)
    assert service.view(station,'2026-09-30')['config'] is None
    def fail(*args, **kwargs): raise ValueError('模拟最终保存失败')
    monkeypatch.setattr(FinancialFactService,'save',fail)
    with pytest.raises(ValueError,match='最终保存失败'): save(service,station,config('10'))
    assert service.view(station,'2026-09-30')['config'] is None


def test_regenerating_current_formal_report_requires_explicit_confirmation(station):
    from urllib.parse import quote
    from fastapi.testclient import TestClient
    from petrol_station_app.app import app
    from petrol_station_app.report_batch_repository import ReportBatchRepository

    set_order_method(station)
    day = '2026-09-30'
    service = DailyPriceService()
    save(service, station, config('10'))
    with database.connect() as connection:
        batch_id = ReportBatchRepository(connection).create_batch(
            ('existing-price-report', 'formal.xlsx', day, station, 'orders_and_shift', 1, 'reports/existing', day),
            status='valid', completed_at=day, report_mode='formal',
        )
    previous = service.view(station, day)
    body = dict(config=config('9.99'), expected_revision=previous['revision'],
                financial_revision=previous['financial_revision'], source_bindings=previous['source_bindings'],
                reason='按确认的固定优惠价重新分档')
    client = TestClient(app, headers={'X-Station': quote(station, safe='')})
    url = f'/api/business-days/{day}/daily-prices'
    response = client.put(url, json=body)
    assert response.status_code == 409
    assert response.json()['detail']['batch_id'] == batch_id
    assert service.view(station, day)['config'] == previous['config']
    response = client.put(url, json={**body, 'confirmed_formal_batch_id': batch_id})
    assert response.status_code == 200, response.text
    assert response.json()['price_tiers'][0]['unit_price'] == '9.99'
    with database.connect() as connection:
        assert connection.execute('SELECT needs_regeneration FROM report_batches WHERE id=?',
                                  (batch_id,)).fetchone()[0] == 1


def test_new_daily_prices_flow_through_preview_save_and_excel(station):
    from pathlib import Path
    from openpyxl import load_workbook
    from petrol_station_app.business_day_application_service import BusinessDayApplicationService
    from petrol_station_app.report_application_service import ReportApplicationService
    set_order_method(station)
    service=DailyPriceService()
    save(service,station,config('9.99'))
    financial=FinancialFactService()
    view=financial.view(station,'2026-09-30')
    assert view['data']['price_tiers'][0]['net_liters']=='10'
    # Customer return is a separate input, never guessed from order quantity.
    facts=deepcopy(view['data'])
    order_allocations = facts['price_tiers'][0]['report_order_allocations']
    facts['price_tiers'][0]['report_returned_liters']='2.5'
    facts['price_tiers'][0]['net_liters']='10.02'
    financial.save(station,'2026-09-30',facts,view['revision'],'对照加油机微调净销量', report_scope='handover')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheets=preview['printable_sheets']['handover']
    assert len(sheets)==1
    cells={c['address']:c for row in sheets[0]['rows'] for c in row['cells']}
    price_cell=next(c for c in cells.values() if c['descriptor'].get('fact_target',{})=={'group':'price_tiers','field':'unit_price','index':0})
    assert price_cell['descriptor']['fixed_discount'] is True
    row=price_cell['address'][1:]
    assert Decimal(str(cells['B'+row]['value']))==Decimal('12.52')
    assert Decimal(str(cells['C'+row]['value']))==Decimal('2.5')
    assert Decimal(str(cells['D'+row]['value']))==Decimal('10.02')
    assert Decimal(str(cells['G'+row]['value']))==10
    assert Decimal(str(cells['K'+row]['value']))==Decimal('99.90')
    assert Decimal(preview['payment']['customer_block']['rows'][0][2]['value'])==100
    quick = next(sheet for sheet in preview['printable_sheets']['sales'] if sheet['name'] == '快报明细')
    adopted = next(c for row in quick['rows'] for c in row['cells']
                   if c['address'].startswith('C') and c['descriptor'].get('automatic_alignment'))
    assert Decimal(str(adopted['value'])) == Decimal('10.02')
    assert financial.view(station,'2026-09-30')['data']['price_tiers'][0]['report_order_allocations'] == order_allocations
    result=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    handover=next(f for f in result['files'] if f['type']=='shift_handover')
    book=load_workbook(Path(handover['path']),data_only=True)
    ws=book['油交接班表']
    assert ws['I'+row].value==9.99 and ws['K'+row].value==99.9
    assert ws['B'+row].value==12.52
    book.close()
