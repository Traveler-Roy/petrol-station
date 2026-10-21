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


def test_two_cent_boundaries_and_nearest_not_first_and_paid_only():
    result = allocate_prices([order('8.07'), order('8.11'), order('8.069999'),
                              order('8.10'), order('8.09', status='已取消'),
                              order('8.09', status='已退款'), order('8.09', status='未知')],
                             config('8.09', '8.12'))
    assert result['issues'] == []
    assert [(r['unit_price'], r['net_liters']) for r in result['price_tiers']] == [('8.07', '1'), ('8.09', '2'), ('8.12', '1')]
    tie = allocate_prices([order('8.10')], config('8.09', '8.11'))
    assert '距离相同' in tie['issues'][0]['message']
    assert tie['price_tiers'] == []


def test_intervals_use_arithmetic_order_mean_separate_channels_and_oils():
    cfg = config('8.09','8.49')
    cfg['oils'].append({'oil':'95#','prices':['8.09','8.49']})
    orders = [order('7', '10'), order('8', '1'), order('8', '3', '微信'),
              order('8.2'), order('8.4','10'), order('8.8'), order('9.0'),
              order('7.6','1', oil='95#'), order('7.8','5', oil='95#')]
    result = allocate_prices(orders, cfg)
    rows = {(r['oil'], r['unit_price']): r for r in result['price_tiers']}
    assert rows['92#','7.50']['net_liters'] == '11'  # Not 78/11.
    assert rows['92#','8.00']['report_channels']['bank'] == '3'
    assert rows['92#','8.30']['net_liters'] == '11'
    assert rows['92#','8.90']['net_liters'] == '2'
    assert rows['95#','7.70']['net_liters'] == '6'
    assert sum(Decimal(r['net_liters']) for r in rows.values()) == sum(Decimal(o['油量(升)']) for o in orders)


def test_same_final_price_merges_channels_but_never_their_means():
    result = allocate_prices([order('8.08','2','储值卡'), order('8.10','3','支付宝'),
                              order('8.09','4','团油')], config('8.09'))
    assert len(result['price_tiers']) == 1
    assert result['price_tiers'][0]['report_channels'] == {'cash':'0','member':'2','bank':'3','third_party':'4'}


def test_list_price_is_anchor_no_count_limit_tied_to_old_eighteen_rows():
    cfg = config(*[str(Decimal('1')+Decimal(i)/10) for i in range(25)])
    cfg['oils'][0]['listed_price'] = '8.61'
    result = allocate_prices([order(p) for p in cfg['oils'][0]['prices']] + [order('8.60')], cfg)
    assert not result['issues'] and len(result['price_tiers']) == 26
    assert result['price_tiers'][-1]['unit_price'] == '8.61'


@pytest.mark.parametrize('prices', [['NaN'], ['Infinity'], ['-1'], ['0'], ['8.091'], ['8.09','8.090']])
def test_invalid_or_duplicate_prices_rejected(prices):
    with pytest.raises(ValueError): canonical_prices(config(*prices))


def test_bad_paid_orders_are_reported_not_silently_dropped():
    zero = order('8'); zero['油量(升)'] = '0'
    result = allocate_prices([zero,order('8',method='未知'),order('8',oil='95#')], config('8'))
    assert len(result['issues']) == 3
    assert result['price_tiers'] == []


def set_order_method(station):
    with database.connect() as c:
        for row in c.execute('SELECT id,payload_json FROM order_records').fetchall():
            payload=json.loads(row['payload_json']);payload['支付方式']='微信'
            c.execute('UPDATE order_records SET payload_json=? WHERE id=?', (json.dumps(payload),row['id']))


def save(service, station, cfg, apply=True, view=None):
    view = view or service.view(station,'2026-09-30')
    return service.save(station,'2026-09-30',cfg,view['revision'],view['financial_revision'],
                        view['source_bindings'],apply,'测试今日价格保存及重新生成')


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
    facts['price_tiers'][0]['report_returned_liters']='2.5'
    financial.save(station,'2026-09-30',facts,view['revision'],'凭证补录回罐')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheets=preview['printable_sheets']['handover']
    assert len(sheets)==1
    cells={c['address']:c for row in sheets[0]['rows'] for c in row['cells']}
    price_cell=next(c for c in cells.values() if c['descriptor'].get('fact_target',{})=={'group':'price_tiers','field':'unit_price','index':0})
    row=price_cell['address'][1:]
    assert Decimal(str(cells['B'+row]['value']))==Decimal('12.5')
    assert Decimal(str(cells['C'+row]['value']))==Decimal('2.5')
    assert Decimal(str(cells['D'+row]['value']))==10
    assert Decimal(str(cells['G'+row]['value']))==10
    assert Decimal(str(cells['K'+row]['value']))==Decimal('99.90')
    assert Decimal(preview['payment']['customer_block']['rows'][0][2]['value'])==100
    result=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    handover=next(f for f in result['files'] if f['type']=='shift_handover')
    book=load_workbook(Path(handover['path']),data_only=True)
    ws=book['油交接班表']
    assert ws['I'+row].value==9.99 and ws['K'+row].value==99.9
    assert ws['B'+row].value==12.5
    book.close()
