import uuid
import pytest
from test_financial_fact_service import station
from petrol_station_app.database import connect
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.report_save_service import save_report
from petrol_station_app.fixed_tank_report import fixed_tank_rows


def test_fixed_save_updates_only_visible_slots_and_keeps_invalid_history_untouched(station):
    service=ShiftWorkflowService()
    old=service.save_draft('2026-09-30',{'tank_rows':[dict(tank_no=3,oil='0#',opening_liters=100)]},station,0,reason='历史合成')
    with connect() as c:
        c.execute("UPDATE shift_tank_readings SET oil='未知油品' WHERE tank_no=3")
        before=dict(c.execute('SELECT * FROM shift_tank_readings').fetchone())
    rows=fixed_tank_rows([]);rows[1]['opening_liters']=555
    body={'request_id':str(uuid.uuid4()),'report_scope':'handover','operations':[{'kind':'shift','body':{'expected_revision':old['revision'],'reason':'报表修改','payload':{'tank_rows':rows}}}]}
    result=save_report(station,'2026-09-30',body)
    assert result['saved']
    assert save_report(station,'2026-09-30',body)==result
    with connect() as c:
        assert dict(c.execute("SELECT * FROM shift_tank_readings WHERE oil='未知油品'").fetchone())==before
    saved=service.shift_queries.for_business_day('2026-09-30',station,'shift')
    assert len(saved['tank_rows'])==6
    assert fixed_tank_rows(saved['tank_rows'])[1]['opening_liters']==555


def test_handover_entry_rejects_new_invalid_oil_and_rolls_back(station):
    service=ShiftWorkflowService()
    with pytest.raises(ValueError,match='实体油罐品种需为'):
        service.save_handover('2026-09-30',{'tank_rows':[dict(tank_no=3,oil='未知油品')]},station,0,reason='非法输入')
    assert service.shift_queries.for_business_day('2026-09-30',station,'shift') is None
