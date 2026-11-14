from copy import deepcopy
from decimal import Decimal
import pytest
from openpyxl import load_workbook
from test_financial_fact_service import station, data
from petrol_station_app.fixed_tank_report import fixed_tank_rows, merge_report_tanks, TANK_SLOTS
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.shift_query_service import ShiftQueryService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.report_application_service import ReportApplicationService


def test_projection_matches_identity_and_does_not_mutate_history():
    old=[dict(tank_no=3,oil='0#',opening_liters=987),
         dict(tank_no=1,oil='92#',opening_liters=123,opening_water_height=6)]
    before=deepcopy(old)
    rows=fixed_tank_rows(old)
    assert [(r['tank_no'],r['oil']) for r in rows]==list(TANK_SLOTS)
    assert rows[1]['opening_liters']==123
    assert rows[3]['opening_liters'] is None
    assert all(r['opening_water_height']==0 for r in rows)
    assert old==before


def test_fixed_save_preserves_non_template_old_rows(station):
    workflow=ShiftWorkflowService()
    old=[dict(tank_no=3,oil='0#',opening_liters=987)]
    workflow.save_draft('2026-09-30',{'tank_rows':old},station,0,reason='历史合成记录')
    rows=fixed_tank_rows([]);rows[3]['opening_liters']=100
    workflow.save_draft('2026-09-30',{'tank_rows':rows,'fixed_tank_report':True},station,1,reason='固定表保存')
    saved=ShiftQueryService().for_business_day('2026-09-30',station,'shift')['tank_rows']
    assert len(saved)==6
    assert next(r for r in saved if r['oil']=='0#' and r['tank_no']==3)['opening_liters']==987
    assert fixed_tank_rows(saved)[3]['opening_liters']==100


@pytest.mark.parametrize('change',['remove','oil','water'])
def test_fixed_save_rejects_structure_or_water_change(change):
    rows=fixed_tank_rows([])
    if change=='remove':rows.pop()
    if change=='oil':rows[0]['oil']='95#'
    if change=='water':rows[0]['opening_water_height']=1
    with pytest.raises(ValueError):merge_report_tanks(rows,[])


def test_preview_export_fixed_slots_zero_and_readings(station):
    rows=fixed_tank_rows([])
    rows[1].update(opening_liters=16461,closing_liters=14594)
    ShiftWorkflowService().save_draft('2026-09-30',{'tank_rows':rows},station,0,reason='合成读数')
    FinancialFactService().save(station,'2026-09-30',data(),0,'合成财务')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheet=preview['printable_sheets']['handover'][0]
    start=sheet['screen_sections'][2]['start']
    cells={c['address']:c for r in sheet['rows'] for c in r['cells']}
    assert not any((r.get('action') or {}).get('group')=='legacy-tank' for r in sheet['rows'])
    for offset,(number,oil) in enumerate(TANK_SLOTS,1):
        r=start+offset
        assert int(cells[f'A{r}']['descriptor']['value'])==number
        assert cells[f'B{r}']['descriptor']['value']==oil
        assert Decimal(str(cells[f'D{r}']['descriptor']['value']))==0
        for col in ('A','B','D'):assert not cells[f'{col}{r}']['descriptor']['editable']
        assert cells[f'C{r}']['descriptor']['editable']
    assert Decimal(str(cells[f'J{start+2}']['descriptor']['value']))==1867
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    path=next(f['path'] for f in generated['files'] if f['type']=='shift_handover')
    book=load_workbook(path,data_only=True)
    try:
        ws=book.active
        assert [(ws.cell(start+i,1).value,ws.cell(start+i,2).value) for i in range(1,6)]==list(TANK_SLOTS)
        assert [ws.cell(start+i,4).value for i in range(1,6)]==[0]*5
        assert ws.cell(start+2,10).value==1867
    finally:book.close()

def test_yesterday_closing_matches_fixed_slots_without_inheriting_structure(station):
    from petrol_station_app.tank_opening_reference import opening_reference
    rows=fixed_tank_rows([])
    for row in rows:row.update(closing_liters=0,closing_total_height=0)
    rows[1].update(closing_liters=123,closing_total_height=45)
    rows.append(dict(tank_no=3,oil='0#',closing_liters=999))
    service=ShiftWorkflowService()
    saved=service.save_draft('2026-09-29',{'tank_rows':rows},station,0,reason='合成前日交班')
    service.confirm_tank_closing('2026-09-29',station,saved['revision'])
    result=opening_reference(fixed_tank_rows([]),station,'2026-09-30',inherit_structure=False)
    assert len(result)==5 and result[1]['opening_liters']==123
    assert result[1]['opening_total_height']==45
    assert result[3]['opening_liters']==0
    assert all(r['opening_water_height']==0 for r in result)
