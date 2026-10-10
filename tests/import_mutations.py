"""Explicit source revision and reason fixtures for removal regressions."""
from petrol_station_app.database import connect
from petrol_station_app.import_revision_repository import ImportRevisionRepository


def deletion_args(batch_id, station, kind='order'):
    with connect() as connection:
        snapshot = ImportRevisionRepository(connection).snapshot(batch_id, station, kind)
    return {'expected_revision': ImportRevisionRepository.revision(snapshot) or '0' * 64,
            'reason': '删除测试资料并验证来源失效'}


def delete_import(client, batch_id):
    listing = client.get('/api/imports')
    assert listing.status_code == 200
    source = next((item for item in listing.json()['batches'] if item['id'] == batch_id), None)
    return client.request('DELETE', '/api/imports/' + batch_id, json={
        'expected_revision': source['revision'] if source else '0' * 64,
        'reason': '删除测试资料并验证来源失效',
    })
def shift_replacement_args(day, station, reason='合成原班报核对后替换'):
    from petrol_station_app.shift_report_query_service import ShiftReportQueryService
    source = ShiftReportQueryService().replacement_for_business_day(day, station)
    return {'expected_replacement_revision': source['expected_revision'], 'replacement_reason': reason}

