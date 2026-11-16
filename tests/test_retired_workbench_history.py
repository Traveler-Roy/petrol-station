"""Removing unreachable implementation must not discard saved origin/audit data."""
import json
from urllib.parse import quote

from fastapi.testclient import TestClient
from petrol_station_app import database
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.revision_service import RevisionService
from test_financial_fact_service import station, data


def test_old_workbench_facts_and_supplements_remain_readable_without_write_entry(station):
    day = '2026-09-30'
    value = data()
    origin = dict(source_hash='a' * 64, revision=1, business_date=day, station_name=station)
    saved = FinancialFactService().save(station, day, value, 0, '历史整理结果')
    legacy = {'source_bindings': {}, 'groups': [], 'excluded': {}, 'rule': 'sales-workbench-v1'}
    with database.connect() as connection:
        day_id = connection.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?', (station, day)).fetchone()[0]
        # Simulate an old saved document whose original inputs have since changed.
        saved['data'].update(sales_workbench_origin=origin, handover_workbench_origin=origin)
        connection.execute('UPDATE financial_day_facts SET payload_json=? WHERE business_day_id=?',
                           (json.dumps(saved['data']), day_id))
        connection.execute('INSERT INTO manual_supplements(business_day_id,category,payload_json,recorded_by,reason,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                           (day_id, 'sales_workbench', json.dumps(legacy), '', '保留原记录', day, day))
        RevisionService().append_fact_in_connection(connection, station, day, 'manual_supplement', 'sales_workbench', 'saved', legacy)
    headers = {'X-Station': quote(station, safe='')}
    client = TestClient(app)
    for method, suffix in [('GET',''),('PUT',''),('POST','/preview'),('POST','/prepare'),('POST','/save-report')]:
        assert client.request(method, f'/api/business-days/{day}/sales-workbench{suffix}', headers=headers).status_code in (404, 405)
    assert FinancialFactService().view(station, day)['data']['sales_workbench_origin'] == origin
    revised = dict(saved['data']);revised['discount_source'] = '修订正常报表'
    current = FinancialFactService().save(station, day, revised, saved['revision'], '正常报表仍可保存')
    assert current['data']['handover_workbench_origin'] == origin
    with database.connect() as connection:
        assert json.loads(connection.execute("SELECT payload_json FROM manual_supplements WHERE business_day_id=? AND category='sales_workbench'", (day_id,)).fetchone()[0]) == legacy
    assert any(r['object_key'] == 'sales_workbench' and r['data'] == legacy
               for r in RevisionService().fact_history(station, day))
