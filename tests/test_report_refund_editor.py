from copy import deepcopy
import json
import pytest

from petrol_station_app import database
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.settlement_calculator import FinancialValidationError
from petrol_station_app.revision_service import RevisionConflictError
from test_financial_fact_service import station, data


def test_bonus_original_cell_is_editable_and_does_not_become_cash(station):
    facts=data(); facts['confirmed']=False
    for row in facts['settlements']:row['recharge_bonus']=None
    facts['recharge_bonus_total']='680'
    service=FinancialFactService()
    saved=service.save(station,'2026-09-30',facts,0,'返利凭证')
    assert saved['data']['recharge_bonus_total']=='680'
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    cells={c['address']:c for row in preview['printable_sheets']['payment'][0]['rows'] for c in row['cells']}
    assert str(cells['H5']['value'])=='680'
    assert cells['H5']['descriptor']['fact_target']=={'group':'report','field':'recharge_bonus_total'}
    assert float(preview['fact_settlement']['metrics']['recharge_principal']['value'])==100
    assert float(preview['fact_settlement']['metrics']['net_cash_inflow']['value'])==180


def test_refund_draft_save_preview_conflict_and_transaction_rollback(station):
    # Original recharge identity is an actual imported record in this isolated DB.
    with database.connect() as c:
        row=c.execute('SELECT r.id,r.payload_json FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?',(station,'2026-09-29')).fetchone()
        payload=json.loads(row['payload_json']);payload['订单号']='充值订单一'
        c.execute('UPDATE order_records SET order_type=?,payload_json=? WHERE id=?',('recharge',json.dumps(payload,ensure_ascii=False),row['id']))
    facts=data(); facts['confirmed']=False
    facts['_refunds']=[dict(original_order_no='充值订单一',refunded_at='2026-09-30 10:00:00',amount='12.34',channel_id='cash',source='退款凭证',manually_confirmed=True,revision=0)]
    service=FinancialFactService()
    preview=service.view(station,'2026-09-30',draft=facts)
    assert preview['refunds'][0]['status']=='confirmed'
    assert service.view(station,'2026-09-30')['refunds']==[]
    saved=service.save(station,'2026-09-30',facts,0,'逐笔核对')
    assert len(saved['refunds'])==1 and saved['refunds'][0]['amount']=='12.34'
    assert '_refunds' not in saved['data']  # Events have a single source of truth.
    again={**saved['data'],'_refunds':deepcopy(saved['report_refund_rows'])}
    again['_refunds'][0]['amount']='20'
    edited=service.save(station,'2026-09-30',again,1,'修订原退款')
    assert len(edited['refunds'])==1 and edited['refunds'][0]['amount']=='20'
    with pytest.raises(RevisionConflictError):service.save(station,'2026-09-30',again,2,'旧退款版本冲突')
    assert service.view(station,'2026-09-30')['revision']==2
    broken={**edited['data'],'_refunds':deepcopy(edited['report_refund_rows'])}
    broken['_refunds'][0]['amount']='25'
    broken['_refunds'].append({**facts['_refunds'][0],'source_event_id':'same-event'})
    broken['_refunds'].append({**facts['_refunds'][0],'source_event_id':'same-event','amount':'14'})
    with pytest.raises(FinancialValidationError):service.save(station,'2026-09-30',broken,2,'重复流水应整笔回滚')
    reloaded=service.view(station,'2026-09-30')
    assert reloaded['revision']==2 and len(reloaded['refunds'])==1 and reloaded['refunds'][0]['amount']=='20'
    broken['_refunds']=[]
    # Omitting a saved event never silently deletes it.
    assert service.save(station,'2026-09-30',broken,2,'不删除原记录')['refunds'][0]['amount']=='20'
