from copy import deepcopy
from uuid import uuid4
import pytest
from test_financial_fact_service import station, data
from petrol_station_app.report_save_service import save_report
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app import database

def request(operations,scope='handover'):
    return dict(request_id=str(uuid4()),report_scope=scope,operations=operations)

def signature():
    return dict(kind='supplement',category='report_signatures',body=dict(data={'cashier':'测试'},reason='测试',expected_revision=0))

def financial():
    return dict(kind='financial',body=dict(data=data(),reason='测试',expected_revision=0))

def test_signature_and_tank_rollback_together(station):
    r=request([signature(),dict(kind='shift',body=dict(payload={'tank_rows':[{'tank_no':0,'oil':'92#'}]},reason='测试',expected_revision=0))])
    with pytest.raises(ValueError):save_report(station,'2026-09-30',r)
    with database.connect() as c:
        assert c.execute('SELECT COUNT(*) FROM report_save_receipts').fetchone()[0]==0
    # Signature revision 0 still valid after failed batch.
    assert save_report(station,'2026-09-30',request([signature()]))['saved']

def test_post_write_read_failure_rolls_back_and_retry_succeeds(station,monkeypatch):
    original=FinancialFactService.view
    r=request([signature(),financial()])
    with monkeypatch.context() as m:
        m.setattr(FinancialFactService,'view',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('read failed')))
        with pytest.raises(RuntimeError):save_report(station,'2026-09-30',r)
    assert original(FinancialFactService(),station,'2026-09-30')['revision']==0
    result=save_report(station,'2026-09-30',r)
    assert result['saved']
    assert save_report(station,'2026-09-30',r)==result
    assert original(FinancialFactService(),station,'2026-09-30')['revision']==1

def test_receipt_rejects_changed_payload_and_cross_report(station):
    r=request([signature()]);save_report(station,'2026-09-30',r)
    changed=deepcopy(r);changed['operations'][0]['body']['data']['cashier']='不同'
    with pytest.raises(ValueError,match='标识'):save_report(station,'2026-09-30',changed)
    with pytest.raises(ValueError,match='不属于'):save_report(station,'2026-09-30',request([signature()],'sales'))

def test_stale_shift_rolls_back_earlier_signature(station):
    from petrol_station_app.revision_service import RevisionConflictError
    r=request([signature(),dict(kind='shift',body=dict(payload={'tank_rows':[]},reason='测试',expected_revision=99))])
    with pytest.raises(RevisionConflictError):save_report(station,'2026-09-30',r)
    assert save_report(station,'2026-09-30',request([signature()]))['results'][0]['supplement']['revision']==1


def test_revising_formal_report_requires_current_batch_confirmation(station):
    from urllib.parse import quote
    from fastapi.testclient import TestClient

    from petrol_station_app.app import app
    from petrol_station_app.report_batch_repository import ReportBatchRepository

    day = '2026-09-30'
    with database.connect() as connection:
        batch_id = ReportBatchRepository(connection).create_batch(
            ('existing', 'formal.xlsx', day, station, 'orders_and_shift', 1, 'reports/existing', day),
            status='valid', completed_at=day, report_mode='formal',
        )

    client = TestClient(app, headers={'X-Station': quote(station, safe='')})
    url = f'/api/business-days/{day}/report-save'
    draft = request([signature()])
    rejected = client.post(url, json=draft)
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()['detail']['code'] == 'report_revision_confirmation_required'
    assert rejected.json()['detail']['batch_id'] == batch_id
    wrong_batch = client.post(url, json={**draft, 'confirmed_formal_batch_id': batch_id + 1})
    assert wrong_batch.status_code == 409
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM report_save_receipts').fetchone()[0] == 0
        assert connection.execute('SELECT needs_regeneration FROM report_batches WHERE id=?', (batch_id,)).fetchone()[0] == 0

    command = {**draft, 'confirmed_formal_batch_id': batch_id}
    saved = client.post(url, json=command)
    assert saved.status_code == 200, saved.text
    assert client.post(url, json=command).json() == saved.json()
    with database.connect() as connection:
        batch = connection.execute('SELECT needs_regeneration, output_dir FROM report_batches WHERE id=?', (batch_id,)).fetchone()
        assert tuple(batch) == (1, 'reports/existing')


def test_report_save_checks_token_before_its_own_source_changes(station):
    from petrol_station_app.revision_service import RevisionConflictError

    day = '2026-09-30'
    service = FinancialFactService()
    before = service.view(station, day)
    cash = dict(kind='supplement', category='return_oil',
                body=dict(data={'cash_actual': None}, reason='恢复系统值', expected_revision=0))
    changes = dict(kind='financial', body=dict(data={**before['reference_data'], 'payment_recharge_refund': '8'},
        expected_revision=before['revision'], expected_report_token=before['report_tokens']['payment'], reason='合成回归'))
    result = save_report(station, day, request([cash, changes], 'payment'))
    assert result['saved']
    assert result['results'][1]['data']['payment_recharge_refund'] == '8'
    with pytest.raises(RevisionConflictError):
        save_report(station, day, request([changes], 'payment'))
