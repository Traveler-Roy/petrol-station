from copy import deepcopy
import pytest
from fastapi.testclient import TestClient
from urllib.parse import quote
from test_financial_fact_service import station
from petrol_station_app.app import app
from petrol_station_app.fixed_tank_report import fixed_tank_rows
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.tank_opening_reference import previous_closing
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.revision_service import RevisionConflictError

PREVIOUS='2026-09-29'
DAY='2026-09-30'

def saved_closing(station):
    rows=fixed_tank_rows([])
    for i,row in enumerate(rows):
        row.update(closing_total_height=i*100, closing_liters=i*1000)
    service=ShiftWorkflowService()
    saved=service.save_draft(PREVIOUS, {'tank_rows':rows,'fixed_tank_report':True},station,0,reason='合成前日读数')
    return service,saved


def test_only_confirmed_exact_previous_day_is_used(station):
    service,saved=saved_closing(station)
    assert not previous_closing(station,DAY)['confirmed']
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    ref=previous_closing(station,DAY)
    assert ref['confirmed']
    assert [r['opening_liters'] for r in ref['tank_rows']]==[0,1000,2000,3000,4000]
    assert [r['opening_total_height'] for r in ref['tank_rows']]==[0,100,200,300,400]
    assert all(r['opening_water_height']==0 for r in ref['tank_rows'])
    assert not previous_closing(station,'2026-10-01')['confirmed']
    assert not previous_closing('other station',DAY)['confirmed']
    preview=BusinessDayApplicationService().report_preview(station,DAY)
    assert [r['opening_liters'] for r in preview['tank_rows']]==[0,1000,2000,3000,4000]
    assert service.shift_queries.for_business_day(DAY,station,'shift') is None
    current=service.save_draft(DAY,{'gun_rows':[]},station,0,reason='合成先存其他内容')
    assert [r['opening_liters'] for r in current['tank_rows']]==[0,1000,2000,3000,4000]


def test_confirmation_invalidated_only_by_changed_closing_and_not_reactivated(station):
    service,saved=saved_closing(station)
    confirmed=service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    saved['tank_rows'][1]['opening_liters']=99
    saved=service.save_draft(PREVIOUS,{'tank_rows':saved['tank_rows']},station,confirmed['revision'],reason='改接班')
    assert previous_closing(station,DAY)['confirmed']
    original=deepcopy(saved['tank_rows'])
    saved['tank_rows'][1]['closing_liters']=999
    saved=service.save_draft(PREVIOUS,{'tank_rows':saved['tank_rows']},station,saved['revision'],reason='改交班')
    assert not previous_closing(station,DAY)['confirmed']
    saved=service.save_draft(PREVIOUS,{'tank_rows':original},station,saved['revision'],reason='恢复旧值')
    assert not previous_closing(station,DAY)['confirmed']
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    assert previous_closing(station,DAY)['confirmed']


def test_saved_today_snapshot_never_overwritten(station):
    service,saved=saved_closing(station)
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    today=fixed_tank_rows([]);today[1]['opening_liters']=234
    service.save_draft(DAY,{'tank_rows':today,'fixed_tank_report':True},station,0,reason='合成人工空白及数字')
    preview=BusinessDayApplicationService().report_preview(station,DAY)
    assert [r['opening_liters'] for r in preview['tank_rows']]==[None,234,None,None,None]


def test_confirmation_requires_complete_saved_readings_and_revision(station):
    service=ShiftWorkflowService()
    with pytest.raises(ValueError):service.confirm_tank_closing(PREVIOUS,station,0)
    service,saved=saved_closing(station)
    with pytest.raises(RevisionConflictError):service.confirm_tank_closing(PREVIOUS,station,0)
    saved['tank_rows'][0]['closing_liters']=None
    saved=service.save_draft(PREVIOUS,{'tank_rows':saved['tank_rows']},station,saved['revision'],reason='清空')
    with pytest.raises(ValueError):service.confirm_tank_closing(PREVIOUS,station,saved['revision'])


def test_confirm_endpoint_retry_and_reference(station):
    service,saved=saved_closing(station)
    headers={'X-Station':quote(station),'X-Save-Request':'tank-confirm-request-0001'}
    with TestClient(app) as client:
        url=f'/api/shifts/{PREVIOUS}/confirm-tank-closing'
        body={'payload':{},'expected_revision':saved['revision']}
        first=client.post(url,headers=headers,json=body)
        assert first.status_code==200,first.text
        assert client.post(url,headers=headers,json=body).json()==first.json()
        ref=client.get(f'/api/shifts/{DAY}/previous-closing',headers=headers)
        assert ref.status_code==200 and ref.json()['confirmed']


def test_inherited_readings_match_excel_export(station):
    from openpyxl import load_workbook
    from petrol_station_app.report_application_service import ReportApplicationService
    service,saved=saved_closing(station)
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    preview=BusinessDayApplicationService().report_preview(station,DAY)
    start=preview['printable_sheets']['handover'][0]['screen_sections'][2]['start']
    generated=ReportApplicationService().generate(station,DAY,'preview',{},None)
    path=next(f['path'] for f in generated['files'] if f['type']=='shift_handover')
    book=load_workbook(path,data_only=True)
    try:
        sheet=book.active
        assert [sheet.cell(start+i+1,3).value for i in range(5)]==[0,100,200,300,400]
        assert [sheet.cell(start+i+1,5).value for i in range(5)]==[0,1000,2000,3000,4000]
        assert [sheet.cell(start+i+1,4).value for i in range(5)]==[0]*5
    finally:book.close()
