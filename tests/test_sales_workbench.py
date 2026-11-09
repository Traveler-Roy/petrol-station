"""Order conservation, explicit drafts and source/report isolation."""
from copy import deepcopy
from decimal import Decimal
import json
import pytest
from petrol_station_app.sales_workbench import calculate, empty_document, trial_document
from petrol_station_app.sales_workbench_service import SalesWorkbenchService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.daily_return_service import DailyReturnService
from petrol_station_app.revision_service import RevisionConflictError
from petrol_station_app import database
from test_financial_fact_service import station, data

DAY='2026-09-30'


def orders():
    return [dict(id='a',oil='92#',liters='10',paid='70',actual_price='7',channel='cash'),
            dict(id='b',oil='92#',liters='1',paid='8',actual_price='8',channel='bank'),
            dict(id='c',oil='95#',liters='2',paid='0',actual_price='0',channel=None)]


def group(ids=('a','b'), **kw):
    return dict(id='g',oil='92#',unit_price='7.5',order_ids=list(ids),adjustment='0',note='',**kw)


def test_mean_and_channel_quantities_are_distinct_from_display_price():
    doc=empty_document({});doc['groups']=[group()];doc['excluded']={'c':'不参与本次统计'}
    result=calculate(doc,orders(),complete=True,handover=True);r=result['rows'][0]
    assert r['arithmetic_price']=='7.50' and r['weighted_price']=='7.09'
    assert r['net_liters']=='11' and r['paid']=='78' and r['report_channels']['cash']=='10'
    assert result['summary']['order_liters']=='13' and result['summary']['excluded_liters']=='2'
    doc['groups'][0]['unit_price']='9.99'
    assert calculate(doc,orders())['rows'][0]['paid']=='78'


@pytest.mark.parametrize('case',['duplicate','mixed','missing','excluded_twice','bad_exclusion','negative','incomplete','missing_price','bad_channel','nan','no_note'])
def test_invalid_documents_never_become_complete_reports(case):
    doc=empty_document({});doc['groups']=[group()];doc['excluded']={'c':'明确排除'}
    if case=='duplicate':doc['groups'][0]['order_ids']=['a','a']
    if case=='mixed':doc['excluded']={};doc['groups'][0]['order_ids'].append('c')
    if case=='missing':doc['groups'][0]['order_ids'].append('nonexistent')
    if case=='excluded_twice':doc['excluded']['a']='重复排除'
    if case=='bad_exclusion':doc['excluded']['c']=''
    if case=='negative':doc['groups'][0].update(adjustment='-12',note='调整')
    if case=='incomplete':doc['excluded']={}
    if case=='missing_price':doc['groups'][0]['unit_price']=None
    if case=='bad_channel':doc['groups'][0]['channels']={'cash':'0','member':'0','bank':'0','third_party':'0'}
    if case=='nan':doc['groups'][0]['unit_price']='NaN'
    if case=='no_note':doc['groups'][0]['adjustment']='.1'
    with pytest.raises(ValueError):calculate(doc,orders(),complete=True,handover=True)


def test_adjustment_requires_explicit_channel_assignment_only_for_handover():
    doc=empty_document({});doc['groups']=[group()];doc['excluded']={'c':'排除'}
    doc['groups'][0].update(adjustment='-.01',note='明确尾差调整')
    assert calculate(doc,orders(),complete=True)['summary']['final_liters']=='10.99'
    with pytest.raises(ValueError,match='渠道'):calculate(doc,orders(),complete=True,handover=True)
    doc['groups'][0]['channels']={'cash':'9.99','member':'0','bank':'1','third_party':'0'}
    assert calculate(doc,orders(),complete=True,handover=True)['rows'][0]['paid']=='78'


def document_for(service, station):
    view=service.view(station,DAY);doc=deepcopy(view['document'])
    doc['groups']=[dict(id='first',oil='92#',unit_price='9',order_ids=[r['id'] for r in view['orders']],adjustment='0',note='',channels={'cash':'10','member':'0','bank':'0','third_party':'0'})]
    return view,doc


def test_save_prepare_adopt_undo_keep_other_report_and_source_immutable(station):
    svc=SalesWorkbenchService();facts=FinancialFactService();initial=facts.save(station,DAY,data(),0,'初始记录')
    view,doc=document_for(svc,station)
    saved=svc.save(station,DAY,doc,view['revision'])
    assert facts.view(station,DAY)['revision']==initial['revision']
    prepared=svc.prepare(station,DAY,'sales',saved['revision'])
    assert facts.view(station,DAY)['revision']==initial['revision']
    result=svc.save_report(station,DAY,'sales',prepared['data'],prepared['revision'],saved['revision'],prepared['source_bindings'])
    for key in ('pumps','price_tiers','settlements'):assert result['data'][key]==initial['data'][key]
    undone=svc.save_report(station,DAY,'sales',prepared['before'],result['revision'],saved['revision'],prepared['source_bindings'])
    assert 'sales_workbench_origin' not in undone['data']
    redo=svc.save_report(station,DAY,'sales',prepared['data'],undone['revision'],saved['revision'],prepared['source_bindings'])
    hand=svc.prepare(station,DAY,'handover',saved['revision'])
    last=svc.save_report(station,DAY,'handover',hand['data'],redo['revision'],saved['revision'],hand['source_bindings'])
    assert last['data']['sales_price_rows']==redo['data']['sales_price_rows']
    assert last['data']['pumps']==initial['data']['pumps']
    assert svc.view(station,DAY)['orders']==view['orders']


def test_source_and_concurrent_revision_conflicts_preserve_old_document(station):
    svc=SalesWorkbenchService();view,doc=document_for(svc,station)
    saved=svc.save(station,DAY,doc,0)
    with pytest.raises(RevisionConflictError):svc.save(station,DAY,doc,0)
    with database.connect() as c:
        c.execute("UPDATE order_records SET payload_json=json_set(payload_json,'$.实付金额',99) WHERE business_day_id=(SELECT id FROM business_days WHERE station_name=? AND business_date=?)",(station,DAY))
    stale=svc.view(station,DAY);assert stale['stale'] and stale['document']==saved['document']
    with pytest.raises(ValueError,match='变化'):svc.save(station,DAY,doc,saved['revision'])
    with pytest.raises(ValueError,match='变化'):svc.prepare(station,DAY,'sales',saved['revision'])


def test_returns_without_discount_config_and_original_price_can_be_explicit(station):
    service=DailyReturnService();v=service.view(station,DAY)
    assert len(v['rows'])==1
    result=service.save(station,DAY,{'rows':[{'oil':'92#','liters':'1'}],'original_prices':{'92#':'10'}},v['revision'],v['financial_revision'],v['source_bindings'],'确认原价和回罐')
    assert result['confirmed'] and result['rows'][0]['listed_price']=='10'
    svc=SalesWorkbenchService();view,doc=document_for(svc,station);saved=svc.save(station,DAY,doc,0)
    hand=svc.prepare(station,DAY,'handover',saved['revision'])
    returned=[r for r in hand['data']['price_tiers'] if r['report_returned_liters']=='1']
    assert len(returned)==1 and Decimal(returned[0]['unit_price'])==10
    assert sum(Decimal(r['net_liters']) for r in hand['data']['price_tiers'])==10


def test_trial_uses_unique_source_ids_not_duplicated_business_numbers():
    src=[]
    for ident,qty in [('one','1'),('two','2')]:
        raw={'订单号':'重复业务号','油号':'92#','油量(升)':qty,'实付金额':str(Decimal(qty)*8),'支付方式':'现金','订单状态':'已支付'}
        src.append(dict(id=ident,oil='92#',liters=qty,paid=raw['实付金额'],actual_price='8',channel='cash',raw=raw))
    result=trial_document(src,{}, {'oils':[{'oil':'92#','prices':['8'],'listed_price':None}]})
    assert set(result['document']['groups'][0]['order_ids'])=={'one','two'}
    assert result['summary']['final_liters']=='3'


def test_read_only_and_cross_station_origin_are_rejected(station,monkeypatch):
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy, BusinessDateLockedError
    from petrol_station_app.settlement_calculator import FinancialValidationError
    svc=SalesWorkbenchService();view,doc=document_for(svc,station);saved=svc.save(station,DAY,doc,0)
    prepared=svc.prepare(station,DAY,'sales',saved['revision'])
    prepared['data']['sales_workbench_origin']['station_name']='另一个站'
    with pytest.raises(FinancialValidationError,match='来源'):
        FinancialFactService().save(station,DAY,prepared['data'],prepared['revision'],'跨站拒绝',report_scope='sales')
    monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None:setattr(self,'today',lambda:date(2026,9,29)))
    with pytest.raises(BusinessDateLockedError):svc.save(station,DAY,doc,saved['revision'])


def test_source_replacement_cannot_be_saved_through_report_editor(station):
    from petrol_station_app.settlement_calculator import FinancialValidationError
    svc=SalesWorkbenchService();view,doc=document_for(svc,station);saved=svc.save(station,DAY,doc,0)
    prepared=svc.prepare(station,DAY,'sales',saved['revision'])
    with database.connect() as c:
        c.execute("UPDATE order_records SET payload_json=json_set(payload_json,'$.实付金额',98) WHERE business_day_id=(SELECT id FROM business_days WHERE station_name=? AND business_date=?)",(station,DAY))
    with pytest.raises(FinancialValidationError,match='来源'):
        FinancialFactService().save(station,DAY,prepared['data'],prepared['revision'],'旧来源拒绝',report_scope='sales')
