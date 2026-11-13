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
