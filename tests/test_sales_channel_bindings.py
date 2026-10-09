import json
from copy import deepcopy

import pytest

from petrol_station_app import database
from petrol_station_app.financial_analytics_service import FinancialAnalyticsService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station, data

DAY = '2026-09-30'


def set_payment(station, payment='cash'):
    with database.connect() as connection:
        row = connection.execute('''SELECT r.id,r.payload_json FROM order_records r JOIN business_days d
            ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?''', (station, DAY)).fetchone()
        payload = json.loads(row['payload_json']);payload['支付方式'] = payment
        connection.execute('UPDATE order_records SET payload_json=? WHERE id=?', (json.dumps(payload),row['id']))
    return row['id']


def rows(station):
    payload = {'data_quality':{'cutoff':DAY,'recent_dates':[DAY],'previous_dates':[]},
               'current_business_date':DAY,'fact_breakdowns':{'oil':[],'payment':[]}}
    return {row['channel_id']:row for row in FinancialAnalyticsService().apply(station,payload)['fact_breakdowns']['payment']}


def reuse_keyword(station):
    service = FinancialFactService()
    old = next(row for row in service.channels(station)['channels'] if row['channel_id']=='cash')
    service.save_channel(station,'cash',{**old,'active':False},old['revision'],'停用旧渠道')
    service.save_channel(station,'new-cash',{'label':'新渠道','kind':'receipt','active':True,'display_order':1,'keywords':['cash']},0,'复用停用渠道关键词')
    return service


def strip_legacy_bindings(station):
    """Simulate a candidate-4 database; retain the real original source/audit history."""
    with database.connect() as connection:
        tables = [('financial_day_facts','business_day_id','SELECT id FROM business_days WHERE station_name=?'),
                  ('business_fact_revisions','id',"SELECT id FROM business_fact_revisions WHERE station_name=? AND object_type='financial_facts'")]
        for table,key,query in tables:
            for row in connection.execute(f'SELECT {key},payload_json FROM {table} WHERE {key} IN ({query})',(station,)).fetchall():
                payload=json.loads(row['payload_json'])
                if table=='financial_day_facts':payload.pop('order_channel_bindings',None)
                else:
                    for value in ['before','after']:
                        if payload.get(value):payload[value].pop('order_channel_bindings',None)
                connection.execute(f'UPDATE {table} SET payload_json=? WHERE {key}=?',(json.dumps(payload),row[key]))


@pytest.mark.parametrize('legacy',[False,True])
def test_keyword_reuse_preserves_80_and_one_order_even_after_reconfirmation(station,legacy):
    identifier=set_payment(station)
    service=FinancialFactService(now=lambda:'2026-09-30 12:00:00')
    view=service.save(station,DAY,data(),0,'首次确认')
    if legacy:strip_legacy_bindings(station)
    before=rows(station)
    assert (before['cash']['paid_amount'],before['cash']['orders'])==('80.00',1)
    with database.connect() as connection:
        original=connection.execute('SELECT payload_json FROM order_records WHERE id=?',(identifier,)).fetchone()[0]
    service=reuse_keyword(station)
    with database.connect() as connection:
        connection.execute('UPDATE business_fact_revisions SET created_at=? WHERE station_name=?',('2026-09-30 12:00:00',station))
    assert service.map_channel(station,'cash')=='new-cash'
    assert rows(station)==before
    # Saving financial amounts again must not rebind existing orders to new keywords.
    saved=service.save(station,DAY,data(),view['revision'],'重新核对金额')
    assert rows(station)==before
    binding=next(iter(saved['data']['order_channel_bindings']['bindings'].values()))
    assert binding['channel_id']=='cash'
    with database.connect() as connection:
        assert connection.execute('SELECT payload_json FROM order_records WHERE id=?',(identifier,)).fetchone()[0]==original


def test_keyword_edit_and_unknown_mapping_are_stable(station):
    set_payment(station,'unknown')
    service=FinancialFactService();service.save(station,DAY,data(),0,'未知来源保留核对')
    assert rows(station)['other']['orders']==1
    channel=next(row for row in service.channels(station)['channels'] if row['channel_id']=='cash')
    service.save_channel(station,'cash',{**channel,'keywords':['unknown']},channel['revision'],'修改关键词')
    service.save(station,DAY,data(),1,'再次确认同一订单')
    assert rows(station)['other']['orders']==1
    assert rows(station)['cash']['orders']==0


def test_new_source_binds_new_channel_while_unchanged_orders_keep_old_identity(station):
    identifier=set_payment(station)
    FinancialFactService().save(station,DAY,data(),0,'旧订单确认')
    service=reuse_keyword(station)
    with database.connect() as connection:
        row=connection.execute('SELECT * FROM order_records WHERE id=?',(identifier,)).fetchone()
        payload=json.loads(row['payload_json']);payload['订单号']='新订单'
        connection.execute('''INSERT INTO order_records(business_day_id,import_batch_id,order_type,order_no,payment_time,payload_json,created_at)
            VALUES (?,?,?,?,?,?,?)''',(row['business_day_id'],row['import_batch_id'],'fuel','新订单',row['payment_time'],json.dumps(payload),row['created_at']))
    before=rows(station)
    assert before['cash']['orders']==1
    assert before['other']['orders']==1  # New source is not silently mapped on read.
    facts=data();facts['settlements'].append({'channel_id':'new-cash','fuel_sales':'80','non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'})
    saved=service.save(station,DAY,facts,1,'确认新来源与渠道结算')
    result=rows(station);assert result['cash']['orders']==result['new-cash']['orders']==1
    assert 'other' not in result
    # A real payment-method correction invalidates only the affected identity.
    set_payment(station,'member')
    service.save(station,DAY,facts,saved['revision'],'修正原单支付方式')
    result=rows(station);assert result['cash']['orders']==0;assert result['member']['orders']==1;assert result['new-cash']['orders']==1


def test_client_cannot_replace_server_owned_bindings(station):
    set_payment(station)
    service=FinancialFactService();view=service.save(station,DAY,data(),0,'确认')
    facts=deepcopy(view['data'])
    for row in facts['order_channel_bindings']['bindings'].values():row['channel_id']='member'
    saved=service.save(station,DAY,facts,1,'金额核对不允许伪造渠道绑定')
    assert next(iter(saved['data']['order_channel_bindings']['bindings'].values()))['channel_id']=='cash'


def test_legacy_without_mapping_history_does_not_guess_current_channel(station):
    set_payment(station)
    service=FinancialFactService();service.save(station,DAY,data(),0,'旧库确认')
    strip_legacy_bindings(station)
    with database.connect() as connection:
        connection.execute("DELETE FROM business_fact_revisions WHERE station_name=? AND object_type='financial_facts'",(station,))
    reuse_keyword(station)
    result=rows(station)
    assert result['cash']['orders']==0 and result['other']['orders']==1
    assert 'new-cash' not in result


def test_legacy_keyword_edit_uses_original_mapping_version(station):
    set_payment(station)
    service=FinancialFactService();service.save(station,DAY,data(),0,'旧版确认')
    strip_legacy_bindings(station)
    channel=next(row for row in service.channels(station)['channels'] if row['channel_id']=='cash')
    service.save_channel(station,'cash',{**channel,'keywords':['changed']},channel['revision'],'改关键词')
    service.save_channel(station,'replacement',{'label':'复用旧词','kind':'receipt','active':True,'display_order':5,'keywords':['cash']},0,'新映射')
    assert service.map_channel(station,'cash')=='replacement'
    result=rows(station)
    assert result['cash']['orders']==1 and result['cash']['paid_amount']=='80.00'
    assert 'replacement' not in result and 'other' not in result


def test_ambiguous_original_mapping_stays_pending_after_keywords_change(station):
    set_payment(station)
    service=FinancialFactService()
    service.save_channel(station,'overlap',{'label':'重叠匹配','kind':'receipt','active':True,'display_order':5,'keywords':['ash']},0,'保留歧义')
    service.save(station,DAY,data(),0,'歧义来源待核对')
    assert rows(station)['other']['orders']==1
    row=next(row for row in service.channels(station)['channels'] if row['channel_id']=='overlap')
    service.save_channel(station,'overlap',{**row,'active':False},row['revision'],'停用重叠关键词')
    service.save(station,DAY,data(),1,'重新核对金额')
    result=rows(station)
    assert result['other']['orders']==1 and result['cash']['orders']==0
