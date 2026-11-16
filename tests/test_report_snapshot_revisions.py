from copy import deepcopy
from threading import Thread, Event
import sqlite3
import pytest
from test_financial_fact_service import station, data
from petrol_station_app import database
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.financial_fact_repository import FinancialFactRepository
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.revision_service import RevisionConflictError

DAY='2026-09-30'

def seeded(station):
    value=data();value['sales_price_rows']=[{'oil':'92#','unit_price':'10','net_liters':'10','report_tier_id':'sales-1'}]
    return FinancialFactService().save(station,DAY,value,0,'initial')

def save_scope(station, view, scope, change):
    value=deepcopy(view['data']);change(value)
    return FinancialFactService().save(station,DAY,value,view['revision'],'report edit',
        report_scope=scope,expected_report_token=view['report_tokens'][scope])

def test_independent_report_save_accepts_old_global_revision_and_keeps_other_fields(station):
    before=seeded(station)
    sales=save_scope(station,before,'sales',lambda d:d['sales_price_rows'][0].update(net_liters='25'))
    paid=save_scope(station,before,'payment',lambda d:d.update(payment_note='cash checked'))
    assert paid['revision']==sales['revision']+1
    assert paid['data']['sales_price_rows'][0]['net_liters']=='25'
    assert paid['data']['payment_note']=='cash checked'
    assert paid['report_tokens']['sales']==sales['report_tokens']['sales']
    assert paid['report_tokens']['handover']==before['report_tokens']['handover']

def test_same_report_aba_and_unscoped_legacy_write_remain_conflicts(station):
    before=seeded(station)
    first=save_scope(station,before,'sales',lambda d:d['sales_price_rows'][0].update(net_liters='25'))
    save_scope(station,first,'sales',lambda d:d['sales_price_rows'][0].update(net_liters='10'))
    with pytest.raises(RevisionConflictError):save_scope(station,before,'sales',lambda d:d.update(traffic_92='7'))
    current=FinancialFactService().view(station,DAY)
    FinancialFactService().save(station,DAY,current['data'],current['revision'],'whole day')
    with pytest.raises(RevisionConflictError):save_scope(station,current,'payment',lambda d:d.update(payment_note='stale'))
    with pytest.raises(RevisionConflictError):FinancialFactService().save(station,DAY,before['data'],before['revision'],'old client',report_scope='payment')

def test_source_changes_invalidate_report_token(station):
    before=seeded(station)
    with database.connect() as connection:
        connection.execute("UPDATE order_records SET payload_json=json_set(payload_json, '$.实付金额', 99) WHERE business_day_id=(SELECT id FROM business_days WHERE station_name=? AND business_date=?)",(station,DAY))
    with pytest.raises(RevisionConflictError):save_scope(station,before,'sales',lambda d:d.update(traffic_92='7'))

def test_snapshot_is_read_only_nested_and_does_not_commit_outer_write(station):
    before=seeded(station)
    with database.read_snapshot_scope():
        with database.connect() as connection:
            with pytest.raises(sqlite3.OperationalError):connection.execute("UPDATE financial_day_facts SET revision=999")
        with database.read_snapshot_scope():assert FinancialFactService().view(station,DAY)['revision']==before['revision']
    with pytest.raises(RuntimeError):
        with database.atomic_write_scope():
            saved=save_scope(station,before,'sales',lambda d:d.update(traffic_92='7'))
            with database.read_snapshot_scope():assert FinancialFactService().view(station,DAY)['revision']==saved['revision']
            raise RuntimeError('rollback')
    assert FinancialFactService().view(station,DAY)['revision']==before['revision']


@pytest.mark.parametrize('journal_mode', ['DELETE', 'WAL'])
def test_preview_freezes_all_reads_and_releases_lock_before_excel_rendering(station,monkeypatch,journal_mode):
    before=seeded(station)
    with database.connect() as connection:
        assert connection.execute('PRAGMA journal_mode='+journal_mode).fetchone()[0].upper()==journal_mode
    from petrol_station_app.shift_query_service import ShiftQueryService
    from petrol_station_app import reports
    original_query=ShiftQueryService.for_business_day
    original_save=FinancialFactRepository.save_facts
    original_render=reports.confirmed_report_documents
    written,finished=Event(),Event();failures=[];threads=[]
    def writer():
        try:save_scope(station,before,'sales',lambda d:d['sales_price_rows'][0].update(net_liters='77'))
        except BaseException as exc:failures.append(exc)
        finally:finished.set()
    def save(repo,*args,**kwargs):
        result=original_save(repo,*args,**kwargs);written.set();return result
    def query(self,*args,**kwargs):
        if not threads:
            thread=Thread(target=writer);threads.append(thread);thread.start()
            assert written.wait(5),failures
        return original_query(self,*args,**kwargs)
    def render(*args,**kwargs):
        assert finished.wait(5),'read lock held during Excel rendering'
        assert not failures
        return original_render(*args,**kwargs)
    monkeypatch.setattr(FinancialFactRepository,'save_facts',save)
    monkeypatch.setattr(ShiftQueryService,'for_business_day',query)
    monkeypatch.setattr(reports,'confirmed_report_documents',render)
    try:preview=BusinessDayApplicationService().report_preview(station,DAY)
    finally:
        for thread in threads:thread.join(6)
    assert preview['financial_view']['revision']==before['revision']
    assert preview['financial_view']['data']['sales_price_rows'][0]['net_liters']=='10'
    assert preview['report_readiness']['financial_revision']==before['revision']
    assert FinancialFactService().view(station,DAY)['data']['sales_price_rows'][0]['net_liters']=='77'


def test_export_rechecks_sources_after_releasing_read_snapshot(station,monkeypatch):
    before=seeded(station)
    from petrol_station_app.report_application_service import ReportApplicationService, ReportApplicationError
    from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService
    original=ReportBatchWorkflowService.begin
    def begin(self,*args,**kwargs):
        # Rendering/publishing starts outside the read scope. A new writer can
        # commit, and the existing publication gate must reject the stale input.
        save_scope(station,before,'sales',lambda d:d['sales_price_rows'][0].update(net_liters='77'))
        return original(self,*args,**kwargs)
    monkeypatch.setattr(ReportBatchWorkflowService,'begin',begin)
    with pytest.raises(ReportApplicationError) as error:ReportApplicationService().generate(station,DAY,'preview',{},None)
    assert error.value.status_code==409


def test_atomic_tank_and_financial_scope_share_one_precondition(station):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    from petrol_station_app.fixed_tank_report import fixed_tank_rows
    from petrol_station_app.report_save_service import save_report
    from uuid import uuid4
    seeded(station)
    shift=ShiftWorkflowService().save_draft(DAY, {'tank_rows':fixed_tank_rows([]),'fixed_tank_report':True}, station,0,reason='tank initial')
    before=FinancialFactService().view(station,DAY)
    rows=fixed_tank_rows([]);rows[0]['opening_liters']=100
    result=save_report(station,DAY,{'request_id':str(uuid4()),'report_scope':'handover','operations':[
        {'kind':'shift','body':{'payload':{'tank_rows':rows,'fixed_tank_report':True},'expected_revision':shift['revision'],'reason':'tank edit'}},
        {'kind':'financial','body':{'data':before['data'],'expected_revision':before['revision'],'expected_report_token':before['report_tokens']['handover'],'reason':'tier edit'}}]})
    assert result['saved']


def test_unrelated_day_is_not_a_conflict_but_payment_channel_change_is(station):
    before=seeded(station)
    FinancialFactService().save(station,'2026-09-29',data(),0,'other day')
    assert FinancialFactService().view(station,DAY)['report_tokens']==before['report_tokens']
    channel=next(row for row in FinancialFactService().channels(station)['channels'] if row['channel_id']=='cash')
    FinancialFactService().save_channel(station,'cash',{**channel,'label':'现金已核对'},channel['revision'],'channel edit')
    with pytest.raises(RevisionConflictError):save_scope(station,before,'payment',lambda d:d.update(payment_note='stale'))
    result=save_scope(station,before,'sales',lambda d:d.update(traffic_92='7'))
    assert result['data']['traffic_92']=='7'


def test_atomic_conflict_rolls_back_earlier_tank_write(station):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    from petrol_station_app.shift_query_service import ShiftQueryService
    from petrol_station_app.fixed_tank_report import fixed_tank_rows
    from petrol_station_app.report_save_service import save_report
    from uuid import uuid4
    seeded(station)
    shift=ShiftWorkflowService().save_draft(DAY, {'tank_rows':fixed_tank_rows([]),'fixed_tank_report':True}, station,0,reason='initial')
    before=FinancialFactService().view(station,DAY)
    save_scope(station,before,'handover',lambda d:d['price_tiers'][0].update(net_liters='11'))
    rows=fixed_tank_rows([]);rows[0]['opening_liters']=100
    with pytest.raises(RevisionConflictError):
        save_report(station,DAY,{'request_id':str(uuid4()),'report_scope':'handover','operations':[
            {'kind':'shift','body':{'payload':{'tank_rows':rows,'fixed_tank_report':True},'expected_revision':shift['revision'],'reason':'edit'}},
            {'kind':'financial','body':{'data':before['data'],'expected_revision':before['revision'],'expected_report_token':before['report_tokens']['handover'],'reason':'edit'}}]})
    saved=ShiftQueryService().for_business_day(DAY,station,'shift')
    assert saved['revision']==shift['revision']
    assert saved['tank_rows']==shift['tank_rows']
