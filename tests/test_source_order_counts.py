"""Item records retain evidence; analytics and history count source orders."""
from datetime import date, timedelta
import json
import sqlite3
from uuid import uuid4

import pytest

from petrol_station_app import database
from petrol_station_app.business_day_query_service import BusinessDayQueryRepository, BusinessDayQueryService
from petrol_station_app.store_line_identity import order_record_key
from station_client import provision_station
from test_operating_analysis import context, seed, mapping


def store_rows(station,day='2026-09-30',paid='0',attendants=('001','001'),total=None,number='S-1'):
    with database.connect() as connection:
        day_id = connection.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?',(station,day)).fetchone()[0]
        batch = connection.execute('SELECT id FROM order_import_batches WHERE station_name=? LIMIT 1',(station,)).fetchone()[0]
        ids = []
        for barcode,attendant in zip(('001','002'),attendants):
            payload = {'订单号':number,'支付时间':day+' 12:00:00','订单状态':'已支付',
                '商品条码':barcode,'商品名称':'商品'+barcode,'数量':1,'实付金额':paid,'加油员':attendant}
            if total is not None:
                payload['订单实付总额'] = total
            cursor = connection.execute('INSERT INTO order_records(business_day_id,import_batch_id,order_type,order_no,payment_time,payload_json,created_at) VALUES (?,?,?,?,?,?,?)',
                (day_id,batch,'store',order_record_key('store',payload),day+' 12:00:00',json.dumps(payload,ensure_ascii=False),'2026-09-30 12:00:00'))
            ids.append(cursor.lastrowid)
        return ids


def test_confirmed_period_and_history_count_two_skus_as_one_order(context):
    station,service = context
    seed(station,'2026-09-30')
    store_rows(station)
    service.save_mapping(station,mapping(),0,'确认排班')
    period = service._period(station,['2026-09-30'])
    assert period['order_count'] == 2 and period['observed_order_count'] == 2
    assert len(period['_orders']) == 3
    team = service._teams(station,period)['teams'][0]
    assert team['order_count'] == 2 and team['sales_settlement'] == '75.00'
    assert team['order_liters'] == '10'
    assert BusinessDayQueryService().history_metadata(station,100)[0]['order_count'] == 2


def test_ambiguous_nonzero_multiline_store_settlement_remains_missing(context):
    station,service = context
    seed(station,'2026-09-30')
    ids = store_rows(station,paid='10')
    service.save_mapping(station,mapping(),0,'确认排班')
    period = service._period(station,['2026-09-30'])
    # Confirmed station settlement is independent of ambiguous order references.
    assert period['metrics']['sales_settlement']['value'] == '75.00'
    teams = service._teams(station,period)
    team = teams['teams'][0]
    assert team['order_count'] == 2
    assert team['sales_settlement'] is None and set(team['missing_order_ids']) == set(ids)
    assert team['order_liters'] == '10'
    assert '整单金额还是行金额' in team['reason'] and teams['reason']


def test_explicit_order_total_is_counted_once_and_never_split_across_items(context):
    station,service = context
    seed(station,'2026-09-30')
    store_rows(station,paid='10',total='10')
    service.save_mapping(station,mapping(),0,'确认排班')
    result = service._teams(station,service._period(station,['2026-09-30']))
    assert result['teams'][0]['sales_settlement'] == '85.00'
    assert result['teams'][0]['order_count'] == 2
    assert result['teams'][0]['missing_order_ids'] == []


def test_conflicting_explicit_order_totals_remain_missing(context):
    station,service = context
    seed(station,'2026-09-30')
    ids = store_rows(station,paid='10',total='10')
    with database.connect() as connection:
        record = connection.execute('SELECT payload_json FROM order_records WHERE id=?',(ids[1],)).fetchone()
        payload = json.loads(record[0]);payload['订单实付总额']='11'
        connection.execute('UPDATE order_records SET payload_json=? WHERE id=?',(json.dumps(payload),ids[1]))
    service.save_mapping(station,mapping(),0,'确认排班')
    team = service._teams(station,service._period(station,['2026-09-30']))['teams'][0]
    assert team['sales_settlement'] is None
    assert '相互冲突' in team['reason']


def test_same_source_order_multiple_attendants_is_one_unmatched_order(context):
    station,service = context
    seed(station,'2026-09-30')
    store_rows(station,attendants=('001','002'))
    service.save_mapping(station,mapping(),0,'排班一')
    service.save_mapping(station,mapping(attendant='002',team='晚班'),0,'排班二')
    result = service._teams(station,service._period(station,['2026-09-30']))
    assert result['teams'][0]['order_count'] == 1
    assert len(result['teams']) == 1
    assert result['unmatched']['order_count'] == 1
    assert result['unmatched']['sales_settlement'] == '0.00'
    assert '多个加油员' in result['unmatched']['reason']


def test_source_count_is_station_date_and_type_scoped_and_cutoff_safe(context):
    station,service = context
    seed(station,'2026-09-29');store_rows(station,day='2026-09-29')
    seed(station,'2026-09-30');store_rows(station)
    other = '同来源号其他站-'+uuid4().hex
    provision_station(other)
    seed(other,'2026-09-29');store_rows(other,day='2026-09-29')
    period = service._period(station,['2026-09-29'])
    assert period['order_count'] == 2
    assert {r['business_date'] for r in period['_orders']} == {'2026-09-29'}
    history = BusinessDayQueryService().history_metadata(station,1)
    assert len(history) == 1 and history[0]['business_date'] == '2026-09-30' and history[0]['order_count'] == 2
    assert service._period(station,['2026-09-29','2026-09-30'])['order_count'] == 4


def test_missing_source_number_uses_record_identity_without_merging(context):
    station,service = context
    seed(station,'2026-09-30')
    ids = store_rows(station)
    with database.connect() as connection:
        for record_id in ids:
            payload = json.loads(connection.execute('SELECT payload_json FROM order_records WHERE id=?',(record_id,)).fetchone()[0])
            payload.pop('订单号')
            connection.execute('UPDATE order_records SET payload_json=? WHERE id=?',(json.dumps(payload),record_id))
    assert service._period(station,['2026-09-30'])['order_count'] == 3
    assert BusinessDayQueryService().history_metadata(station,1)[0]['order_count'] == 3


def test_history_order_identity_batches_more_than_four_hundred_dates_without_json1(tmp_path):
    path = tmp_path/'history.db'
    connection = sqlite3.connect(path)
    connection.executescript('''CREATE TABLE business_days(id INTEGER PRIMARY KEY,station_name TEXT,business_date TEXT,status TEXT,shift_report_mode TEXT,updated_at TEXT);
        CREATE TABLE order_records(id INTEGER PRIMARY KEY,business_day_id INTEGER,import_batch_id TEXT,payment_time TEXT,order_type TEXT,payload_json TEXT);
        CREATE TABLE shift_report_imports(id INTEGER PRIMARY KEY,business_day_id INTEGER,station_name TEXT);''')
    first = date(2024,1,1)
    for offset in range(1001):
        day = (first+timedelta(days=offset)).isoformat()
        day_id = offset+1
        connection.execute('INSERT INTO business_days VALUES (?,?,?,?,?,?)',(day_id,'站点甲',day,'open','pending',''))
        for item in range(2):
            connection.execute('INSERT INTO order_records VALUES (?,?,?,?,?,?)',(offset*2+item+1,day_id,'batch',day+' 10:00:00','store',json.dumps({'订单号':'S-1','商品名称':str(item)})))
    connection.execute('INSERT INTO business_days VALUES (?,?,?,?,?,?)',(2000,'其他站',first.isoformat(),'open','pending',''))
    connection.execute('INSERT INTO order_records VALUES (?,?,?,?,?,?)',(9999,2000,'other',first.isoformat()+' 10:00:00','store','{"订单号":"other"}'))
    connection.commit();connection.close()
    statements = []
    def connect():
        c = sqlite3.connect(path);c.row_factory=sqlite3.Row
        def forbid_json1(name,*args):
            raise AssertionError('History must work without SQLite JSON1')
        c.create_function('json_extract',-1,forbid_json1)
        c.set_trace_callback(statements.append)
        return c
    rows = BusinessDayQueryService(connect).history_metadata('站点甲',1001)
    assert len(rows) == 1001 and all(row['order_count']==1 for row in rows)
    payload_queries = [s for s in statements if 'SELECT r.id,r.order_type,r.payload_json' in s]
    assert len(payload_queries) == 3
    assert all('json_' not in s for s in statements)
