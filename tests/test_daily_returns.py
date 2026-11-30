from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path

import pytest
from petrol_station_app import database
from petrol_station_app.daily_prices import allocate_prices
from petrol_station_app.daily_price_service import DailyPriceService
from petrol_station_app.daily_return_service import DailyReturnService
from petrol_station_app.daily_returns import apply_returns, canonical_returns
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.revision_service import RevisionConflictError
from test_daily_prices import config, order, save, set_order_method
from test_financial_fact_service import station, data


def prices(original='11'):
    cfg = config('10'); cfg['oils'][0]['listed_price'] = original
    return cfg


def prepare(station):
    set_order_method(station)
    save(DailyPriceService(), station, prices())


def confirm(station, liters='1', view=None):
    service = DailyReturnService()
    view = view or service.view(station, '2026-09-30')
    return service.save(station, '2026-09-30', {'rows': [{'oil': '92#', 'liters': liters}]},
        view['revision'], view['financial_revision'], view['source_bindings'], '确认实际回罐')


def shift(station, extra_price=None):
    with database.connect() as c:
        day_id = c.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?', (station, '2026-09-30')).fetchone()[0]
        guns=[{'oil':'92#', 'price':11, 'start_volume':100, 'end_volume':111}]
        if extra_price: guns.append({'oil':'92#', 'price':extra_price, 'start_volume':20, 'end_volume':20})
        c.execute('''INSERT INTO shift_report_imports(id,business_day_id,station_name,filename,file_hash,stored_path,
          shift_label,shift_date,shift_start,shift_end,report_station_name,gun_payload_json,oil_payload_json,
          tank_payload_json,finance_payload_json,warnings_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
          ('return-test',day_id,station,'synthetic.xlsx','return-test','', '', '2026-09-30','','',station,
           json.dumps({'guns':guns}),json.dumps({'oils':[{'oil':'92#','machine_price':11}]}),'{}','{}','[]','2026-09-30'))


def test_original_price_sources_unique_or_conflicting_and_difference_not_return(station):
    shift(station)
    v=DailyPriceService().view(station,'2026-09-30')
    assert v['original_prices']['92#']['listed_price']=='11.00'
    r=DailyReturnService().view(station,'2026-09-30')['rows'][0]
    assert r['gross_liters']=='11' and r['difference']=='1'
    assert r['liters'] is None
    with database.connect() as c:
        c.execute('UPDATE shift_report_imports SET oil_payload_json=?', (json.dumps({'oils':[{'oil':'92#','machine_price':12}]}),))
    v=DailyPriceService().view(station,'2026-09-30')
    assert v['original_prices']['92#']['listed_price'] is None
    assert v['original_prices']['92#']['prices']==['11.00','12.00']


def test_all_oils_return_only_row_no_sales_or_money_and_idempotence():
    cfg={'oils':[{'oil':oil,'prices':['8'],'listed_price':'9'} for oil in ('92#','95#','0#')]}
    tiers=allocate_prices([order('8', oil=oil) for oil in ('92#','95#')],cfg)['price_tiers']
    returns={'rows':[{'oil':oil,'liters':'2.5'} for oil in ('92#','95#','0#')]}
    out=apply_returns(tiers,cfg,returns)
    assert len(out)==5
    assert sum(Decimal(r['net_liters']) for r in out)==2
    assert sum(Decimal(r['report_returned_liters']) for r in out)==Decimal('7.5')
    for r in out:
        if Decimal(r['unit_price'])==9:
            assert r['net_liters']=='0' and set(r['report_channels'].values())=={'0'}
    assert apply_returns(out,cfg,returns)==out


@pytest.mark.parametrize('value', ['',None,'-1','NaN','Infinity','0.0001'])
def test_returns_require_explicit_nonnegative_value(value):
    with pytest.raises(ValueError): canonical_returns({'rows':[{'oil':'92#','liters':value}]},['92#'])


def test_missing_original_blocks_positive_but_explicit_zero_is_valid(station):
    set_order_method(station); save(DailyPriceService(),station,config('10'))
    with pytest.raises(ValueError,match='原价'): confirm(station)
    assert not DailyReturnService().view(station,'2026-09-30')['has_saved']
    result=confirm(station,'0')
    assert result['confirmed']
    row=FinancialFactService().view(station,'2026-09-30')['data']['price_tiers'][0]
    assert row['report_returned_liters']=='0'


def test_persistence_regeneration_preserves_returns_and_requires_review(station):
    prepare(station); first=confirm(station,'2.5')
    assert first['confirmed']
    assert DailyReturnService().view(station,'2026-09-30')['rows'][0]['liters']=='2.5'
    save(DailyPriceService(),station,prices('12'))
    review=DailyReturnService().view(station,'2026-09-30')
    assert not review['confirmed'] and review['rows'][0]['liters']=='2.5'
    tiers=FinancialFactService().view(station,'2026-09-30')['data']['price_tiers']
    assert [(r['unit_price'],r['report_returned_liters']) for r in tiers]==[('10.00','0'),('12.00','2.5')]
    confirm(station,'2.5')
    assert sum(Decimal(r['report_returned_liters']) for r in FinancialFactService().view(station,'2026-09-30')['data']['price_tiers'])==Decimal('2.5')


@pytest.mark.parametrize('legacy', [False, True])
def test_discount_only_change_keeps_return_confirmation(station, legacy):
    prepare(station)
    assert confirm(station, '2.5')['confirmed']
    if legacy:
        with database.connect() as c:
            c.execute("UPDATE manual_supplements SET payload_json=json_remove(payload_json, '$.review_basis') "
                      "WHERE category='daily_returns'")
    cfg = prices()
    cfg['oils'][0]['prices'] = ['9.99']
    cfg['oils'].append({'oil':'95#', 'prices':['9.80']})
    save(DailyPriceService(), station, cfg)
    review = DailyReturnService().view(station, '2026-09-30')
    assert review['confirmed']
    assert [(r['oil'], r['liters']) for r in review['rows']] == [('92#', '2.5')]
    assert next(r for r in FinancialFactService().view(station,'2026-09-30')['data']['price_tiers']
                if r['unit_price']=='11.00')['report_returned_liters'] == '2.5'


def test_existing_records_suggested_and_original_pumps_preserved(station):
    set_order_method(station)
    original=data(); original['pumps']=[{'oil':'92#','gross_liters':'7','returned_liters':'0.4'}, {'oil':'92#','gross_liters':'4','returned_liters':'0.6'}]
    financial=FinancialFactService();financial.save(station,'2026-09-30',original,0,'原记录')
    save(DailyPriceService(),station,prices())
    view=DailyReturnService().view(station,'2026-09-30')
    assert Decimal(view['rows'][0]['liters'])==1 and not view['confirmed']
    confirm(station)
    view=financial.view(station,'2026-09-30')
    assert view['data']['pumps']==original['pumps']
    from petrol_station_app.settlement_calculator import calculate_settlement
    result=calculate_settlement({**view['data'],'confirmed':True},[],{r['channel_id']:r for r in financial.channels(station)['channels']},order_count=1)
    assert not any(i['code']=='pump_or_return_missing' for i in result['missing_items'])
    assert Decimal(result['oil_metrics']['92#']['returned_liters']) == 1
    assert Decimal(result['oil_metrics']['92#']['gross_liters']) == 11


def test_conflicts_and_atomic_rollback(station,monkeypatch):
    prepare(station); service=DailyReturnService(); before=service.view(station,'2026-09-30')
    confirm(station,'0')
    with pytest.raises(RevisionConflictError): confirm(station,'1',before)
    def fail(*args,**kwargs):raise ValueError('模拟最终失败')
    monkeypatch.setattr(FinancialFactService,'save',fail)
    with pytest.raises(ValueError,match='最终失败'): confirm(station,'2')
    assert service.view(station,'2026-09-30')['rows'][0]['liters']=='0'


def test_source_change_conflict_and_config_only_requires_regeneration(station):
    prepare(station); old=DailyReturnService().view(station,'2026-09-30')
    shift(station)
    with pytest.raises(RevisionConflictError):confirm(station,'1',old)
    with pytest.raises(ValueError,match='重新生成'):confirm(station,'1')
    save(DailyPriceService(),station,prices())
    confirm(station,'1')
    save(DailyPriceService(),station,prices('12'),False)
    assert not DailyReturnService().view(station,'2026-09-30')['confirmed']
    with pytest.raises(ValueError,match='重新生成'):confirm(station,'1')


def test_returns_cannot_be_moved_in_report_and_exports_have_zero_money(station):
    from petrol_station_app.business_day_application_service import BusinessDayApplicationService
    from petrol_station_app.report_application_service import ReportApplicationService
    from openpyxl import load_workbook
    prepare(station); confirm(station,'2.5')
    financial=FinancialFactService();view=financial.view(station,'2026-09-30')
    bad=deepcopy(view['data']);bad['price_tiers'][0]['report_returned_liters']='2.5'
    with pytest.raises(ValueError,match='回罐'): financial.save(station,'2026-09-30',bad,view['revision'],'错误移动')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    assert preview['daily_return_review']['confirmed']
    cells={c['address']:c for row in preview['printable_sheets']['handover'][0]['rows'] for c in row['cells']}
    price=next(c for c in cells.values() if c['descriptor'].get('fact_target',{})=={'group':'price_tiers','field':'unit_price','index':1})
    row=price['address'][1:]
    for col,val in [('B',2.5),('C',2.5),('D',0),('J',0),('K',0),('L',0),('M',0)]: assert Decimal(str(cells[col+row]['value']))==Decimal(str(val))
    assert not cells['C'+row]['descriptor'].get('fact_target')
    assert Decimal(preview['payment']['customer_block']['rows'][0][2]['value'])==100
    result=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    book=load_workbook(Path(next(f['path'] for f in result['files'] if f['type']=='shift_handover')),data_only=True)
    ws=book['油交接班表']; assert ws['B'+row].value==2.5 and ws['C'+row].value==2.5 and ws['K'+row].value==0
    book.close()


def test_old_tier_returns_survive_first_regeneration_as_review_suggestions(station):
    prepare(station)
    financial=FinancialFactService();view=financial.view(station,'2026-09-30')
    old=deepcopy(view['data']);old['price_tiers'][0]['report_returned_liters']='2.5'
    financial.save(station,'2026-09-30',old,view['revision'],'旧版表内回罐')
    save(DailyPriceService(),station,prices('12'))
    view=DailyReturnService().view(station,'2026-09-30')
    assert view['rows'][0]['liters']=='2.5' and not view['confirmed']
    confirm(station,'2.5')
    tiers=financial.view(station,'2026-09-30')['data']['price_tiers']
    assert next(r for r in tiers if r['unit_price']=='12.00')['report_returned_liters']=='2.5'


def test_config_only_cannot_commit_missing_original_before_returning_error(station):
    prepare(station);confirm(station,'1')
    service=DailyPriceService();before=service.view(station,'2026-09-30')
    with pytest.raises(ValueError,match='原价'):
        save(service,station,config('10'),False)
    after=service.view(station,'2026-09-30')
    assert after['config']==before['config'] and after['revision']==before['revision']
