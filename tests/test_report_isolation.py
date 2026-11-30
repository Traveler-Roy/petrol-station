"""Business boundaries: report edits must not mutate another report's facts."""
from copy import deepcopy
from decimal import Decimal
import json

import pytest
from openpyxl import load_workbook

from petrol_station_app import database
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.revision_service import RevisionConflictError
from petrol_station_app.settlement_calculator import FinancialValidationError
from test_financial_fact_service import station, data

DAY='2026-09-30'


def seed(station):
    facts=data();facts['confirmed']=False
    facts['pumps'][0]['report_row_id']='original-handover'
    facts['price_tiers'][0].update(report_row_id='original-handover',report_channels={'cash':'4','member':'6','bank':'0','third_party':'0'})
    return FinancialFactService().save(station,DAY,facts,0,'隔离系统参考',system_update=True)


def cells(preview,report,name=None):
    sheet=next(s for s in preview['printable_sheets'][report] if name is None or s['name']==name)
    return {c['address']:c for row in sheet['rows'] for c in row['cells']}


@pytest.mark.parametrize(('scope', 'group', 'adjusted', 'sheet', 'address'), [
    ('sales', 'sales_price_rows', '9.96', '快报明细', 'C3'),
    ('handover', 'price_tiers', '10.04', '油交接班表', 'D19'),
])
def test_manual_volume_discrepancy_survives_first_save_and_export(station, scope, group, adjusted, sheet, address):
    service = FinancialFactService()
    before = service.save(station, DAY, data(), 0, '建立原始资料', system_update=True)
    draft = deepcopy(before['data'])
    source = service.order_sources(station, DAY)
    order = source['rows'][0]
    allocation = [{'id': order['id'], 'liters': order['liters']}]
    draft[group][0].update(net_liters=adjusted, report_order_allocations=allocation,
                           report_order_binding=source['binding'])
    service.save(station, DAY, draft, before['revision'], '按交班凭据修正销量', report_scope=scope)
    reloaded = service.view(station, DAY)['data']
    assert reloaded[group][0]['report_order_allocations'] == allocation
    assert reloaded[group][0]['net_liters'] == adjusted
    if scope == 'sales':
        assert reloaded['price_tiers'] == before['data']['price_tiers']
    else:
        assert reloaded['sales_price_rows'][0]['net_liters'] == adjusted
    assert service.order_sources(station, DAY) == source
    files = ReportApplicationService().generate(station, DAY, 'preview', {}, None)['files']
    kind = 'sales_daily' if scope == 'sales' else 'shift_handover'
    workbook = load_workbook(next(f['path'] for f in files if f['type'] == kind), data_only=True)
    try:
        assert Decimal(str(workbook[sheet][address].value)) == Decimal(adjusted)
    finally:
        workbook.close()


def test_sales_insert_save_reload_export_does_not_touch_saved_handover_or_receipts(station):
    service=FinancialFactService();before=seed(station);app=BusinessDayApplicationService()
    old=cells(app.report_preview(station,DAY),'handover');draft=deepcopy(before['data'])
    draft['sales_price_rows'].append(dict(oil='95#',report_tier_id='sales-new',unit_price='8.38',net_liters='59.55'))
    draft['pumps'][0]['gross_liters']='999';draft['price_tiers'][0]['unit_price']='999'
    draft['settlements'][0]['fuel_sales']='999'
    saved=service.save(station,DAY,draft,before['revision'],'销售新增',report_scope='sales')
    for group in ('pumps','price_tiers','settlements'):assert saved['data'][group]==before['data'][group]
    assert len(saved['data']['sales_price_rows'])==2
    preview=app.report_preview(station,DAY)
    assert {a:c['value'] for a,c in old.items()}=={a:c['value'] for a,c in cells(preview,'handover').items()}
    quick=cells(preview,'sales','快报明细')
    assert Decimal(str(quick['C4']['value']))==Decimal('59.55')
    assert quick['B4']['descriptor']['fact_target']['group']=='sales_price_rows'
    assert quick['D5']['value']!=cells(preview,'sales','销售快报')['C4']['value']
    result=ReportApplicationService().generate(station,DAY,'preview',{},None)
    for output in result['files']:
        book=load_workbook(output['path'],data_only=True)
        if output['type']=='sales_daily':assert book['快报明细']['C4'].value==59.55
        if output['type']=='shift_handover':assert book['油交接班表']['I19'].value==10
        book.close()


@pytest.mark.parametrize('field,value',[('oil','95#'),('unit_price','8.38'),('net_liters','50'),('report_previous_volume','7')])
def test_sales_fields_remain_independent_after_reopen(station,field,value):
    service=FinancialFactService();before=seed(station);draft=deepcopy(before['data'])
    draft['sales_price_rows'][0][field]=value
    saved=service.save(station,DAY,draft,before['revision'],'销售修订',report_scope='sales')
    assert saved['data']['pumps']==before['data']['pumps']
    assert saved['data']['price_tiers']==before['data']['price_tiers']
    assert service.view(station,DAY)['data']['sales_price_rows'][0][field]==value


def test_sales_delete_and_explicit_empty_survive_reload_without_deleting_pump(station):
    service=FinancialFactService();before=seed(station);draft=deepcopy(before['data']);draft['sales_price_rows']=[]
    saved=service.save(station,DAY,draft,before['revision'],'销售清空',report_scope='sales')
    assert saved['data']['sales_price_rows']==[]
    assert saved['data']['pumps']==before['data']['pumps']
    assert saved['data']['price_tiers']==before['data']['price_tiers']
    quick=cells(BusinessDayApplicationService().report_preview(station,DAY),'sales','快报明细')
    assert quick['C3']['value'] is None
    assert quick['B3']['value'] is None


def test_handover_and_payment_scopes_preserve_owned_sales_and_legitimate_recharge(station):
    service=FinancialFactService();before=seed(station)
    original=service.save(station,DAY,before['data'],before['revision'],'接受销售参考',report_scope='sales')
    owned=deepcopy(original['data']['sales_price_rows']);draft=deepcopy(original['data'])
    draft['pumps'][0]['gross_liters']='21';draft['sales_price_rows'][0]['net_liters']='999'
    changed=service.save(station,DAY,draft,original['revision'],'交接班改走字',report_scope='handover')
    assert changed['data']['sales_price_rows']==owned
    assert changed['data']['price_tiers'][0]['net_liters']=='20'
    draft=deepcopy(changed['data']);draft['settlements'][0]['recharge_principal']='150';draft['pumps'][0]['gross_liters']='999';draft['sales_price_rows']=[]
    paid=service.save(station,DAY,draft,changed['revision'],'充值修改',report_scope='payment')
    assert paid['data']['sales_price_rows']==owned
    assert paid['data']['pumps']==changed['data']['pumps']
    main=cells(BusinessDayApplicationService().report_preview(station,DAY),'sales','销售快报')
    label=next(c['address'][1:] for c in main.values() if c['value']=='油充值金额')
    assert Decimal(str(main['B'+label]['value']))==150
    legacy=deepcopy(paid['data']);legacy.pop('sales_price_rows')
    preserved=service.save(station,DAY,legacy,paid['revision'],'兼容旧调用')
    assert preserved['data']['sales_price_rows']==owned


def test_scoped_save_keeps_revision_validation_and_rejects_bad_scope(station):
    service=FinancialFactService();before=seed(station)
    with pytest.raises(FinancialValidationError,match='范围'):
        service.save(station,DAY,before['data'],before['revision'],'错误范围',report_scope='unknown')
    with pytest.raises(RevisionConflictError):
        service.save(station,DAY,before['data'],0,'旧窗口',report_scope='sales')
    assert service.view(station,DAY)['revision']==before['revision']


def test_independent_quick_tons_total_uses_source_precision_before_display_rounding(station):
    service=FinancialFactService();before=seed(station);draft=deepcopy(before['data'])
    draft['sales_price_rows']=[dict(oil='92#',report_tier_id=str(i),unit_price='10',net_liters='0.0666') for i in range(101)]
    saved=service.save(station,DAY,draft,before['revision'],'独立明细精度',report_scope='sales')
    preview=BusinessDayApplicationService().report_preview(station,DAY)
    quick=cells(preview,'sales','快报明细');row=next(c['address'][1:] for c in quick.values() if c['value']=='合计')
    assert quick['D'+row]['display']=='0.01'
    assert Decimal(str(quick['D'+row]['value']))==Decimal('0.00504495')
    assert saved['data']['price_tiers']==before['data']['price_tiers']
    output=ReportApplicationService().generate(station,DAY,'preview',{},None)
    book=load_workbook(next(f['path'] for f in output['files'] if f['type']=='sales_daily'),data_only=True)
    assert Decimal(str(book['快报明细']['D'+row].value))==Decimal('0.00504495')
    assert book['快报明细']['D'+row].number_format=='0.00';book.close()


def test_legacy_manual_rows_are_read_without_writing_and_owned_copy_wins(station):
    service=FinancialFactService();before=seed(station)
    with database.connect() as c:
        day=c.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?',(station,DAY)).fetchone()[0]
        c.execute('INSERT INTO manual_supplements(business_day_id,category,payload_json,recorded_by,reason,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                  (day,'price_detail',json.dumps({'rows':[{'oil':'95#','unit_price':8.38,'today_volume':59.65,'previous_volume':17.63}]}),'','旧人工快报','2026-09-30','2026-09-30'))
    view=service.view(station,DAY)
    assert Decimal(view['data']['sales_price_rows'][0]['net_liters'])==Decimal('59.65')
    with database.connect() as c:
        stored=json.loads(c.execute('SELECT payload_json FROM financial_day_facts WHERE business_day_id=?',(day,)).fetchone()[0])
    assert 'sales_price_rows' not in stored
    saved=service.save(station,DAY,view['data'],view['revision'],'销售独立保存',report_scope='sales')
    assert saved['data']['price_tiers']==before['data']['price_tiers']
    assert saved['data']['sales_price_rows']==view['data']['sales_price_rows']


@pytest.mark.parametrize('scope', ['sales','payment'])
def test_unrelated_scope_legacy_return(station, scope):
    from test_daily_returns import prepare, confirm
    prepare(station)
    confirm(station, '2.5')
    service = FinancialFactService()
    saved = service.view(station, DAY)
    # Simulate a historical snapshot missing its confirmed return allocation.
    with database.connect() as conn:
        old = deepcopy(saved['data'])
        for row in old['price_tiers']:
            row.pop('report_returned_liters', None)
        day_id = conn.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?',(station,DAY)).fetchone()[0]
        conn.execute('UPDATE financial_day_facts SET payload_json=? WHERE business_day_id=?',(json.dumps(old),day_id))
    view = service.view(station, DAY)
    draft = deepcopy(view['data'])
    if scope == 'sales':
        draft['sales_price_rows'] = [{'report_tier_id':'own','oil':'92#','net_liters':'10.04','unit_price':'10'}]
    else:
        draft['payment_note']='核对完毕'
    BusinessDayApplicationService().report_preview(station, DAY, draft=draft, report_scope=scope)
    saved = service.save(station, DAY, draft, view['revision'], '只改本表', report_scope=scope,
                         expected_report_token=view['report_tokens'][scope])
    assert saved['data']['price_tiers'] == old['price_tiers']
    field = 'sales_price_rows' if scope == 'sales' else 'payment_note'
    assert saved['data'][field] == draft[field]
    with pytest.raises(FinancialValidationError, match='回罐统一归入原价档'):
        service.save(station, DAY, saved['data'], saved['revision'], '核对交接班', report_scope='handover')


def test_quick_detail_automatically_follows_saved_tiers_until_manually_overridden(station):
    service = FinancialFactService()
    before = seed(station)
    assert before['sales_follow_handover']
    draft = deepcopy(before['data'])
    draft['pumps'][0]['gross_liters'] = '12'
    draft['price_tiers'][0]['unit_price'] = '8.42'
    settled = service.save(station, DAY, draft, before['revision'], '整理价档', report_scope='handover')
    assert settled['sales_follow_handover']
    quick = cells(BusinessDayApplicationService().report_preview(station, DAY), 'sales', '快报明细')
    assert Decimal(str(quick['C3']['value'])) == 11
    assert Decimal(str(quick['B3']['value'])) == Decimal('8.42')
    for address, field in [('B3', 'unit_price'), ('C3', 'net_liters')]:
        descriptor = quick[address]['descriptor']
        assert descriptor['automatic_alignment']
        assert Decimal(str(descriptor['calculated_origin'])) == Decimal(before['data']['sales_price_rows'][0][field])

    draft = deepcopy(settled['data'])
    draft['sales_price_rows'][0]['net_liters'] = '5'
    manual = service.save(station, DAY, draft, settled['revision'], '手工调整', report_scope='sales')
    assert not manual['sales_follow_handover']
    draft = deepcopy(manual['data'])
    draft['pumps'][0]['gross_liters'] = '13'
    edited = service.save(station, DAY, draft, manual['revision'], '再次整理价档', report_scope='handover')
    assert edited['data']['sales_price_rows'][0]['net_liters'] == '5'

    draft = {**edited['data'], 'sales_follow_handover': True}
    reset = service.save(station, DAY, draft, edited['revision'], '改为跟随价档', report_scope='sales')
    assert reset['sales_follow_handover']
    assert Decimal(reset['data']['sales_price_rows'][0]['net_liters']) == 12
    assert reset['data']['price_tiers'] == edited['data']['price_tiers']
    output = ReportApplicationService().generate(station, DAY, 'preview', {}, None)
    book = load_workbook(next(f['path'] for f in output['files'] if f['type'] == 'sales_daily'), data_only=True)
    assert book['快报明细']['C3'].value == 12
    book.close()


def test_legacy_return_seed_follows_merged_tier_without_replacing_manual_sales(station, monkeypatch):
    from petrol_station_app import report_import_reference
    from petrol_station_app.report_fact_scope import sales_rows

    service = FinancialFactService()
    imported = report_import_reference.imported_reference

    def old_order_reference(*args):
        values, summary = imported(*args)
        values['sales_price_rows'] = sales_rows(values)
        return values, summary

    # Reproduce the older writer, then keep the old sales snapshot on disk
    # during a handover-only edit as an already-installed version would.
    monkeypatch.setattr(report_import_reference, 'imported_reference', old_order_reference)
    old = service.view(station, DAY)['reference_data']
    seeded = service.save(station, DAY, old, 0, '核对回罐', system_update=True)
    assert seeded['sales_follow_handover']
    monkeypatch.setattr(report_import_reference, 'imported_reference', imported)
    with database.connect() as conn:
        day_id, raw = conn.execute('SELECT business_day_id,payload_json FROM financial_day_facts').fetchone()
        saved = json.loads(raw)
        before = deepcopy(saved)
        saved['price_tiers'] = [dict(oil='92#', unit_price='7.95', net_liters='156.07', report_tier_id='merged')]
        conn.execute('UPDATE financial_day_facts SET payload_json=?,revision=2 WHERE business_day_id=?',
                     (json.dumps(saved), day_id))
        service.revisions.append_fact_in_connection(conn, station, DAY, 'financial_facts', 'daily', 'updated',
            {'before':before, 'after':saved, 'system_update':False, 'report_scope':'handover'},
            source_id='报表', reason='旧版合并', revision=2)

    view = service.view(station, DAY)
    assert view['sales_follow_handover']
    quick = cells(BusinessDayApplicationService().report_preview(station, DAY), 'sales', '快报明细')
    assert Decimal(str(quick['B3']['value'])) == Decimal('7.95')
    assert Decimal(str(quick['C3']['value'])) == Decimal('156.07')
    assert quick['A3']['value'] == '92#'
    for address, source_col in [('B3', 'I'), ('C3', 'D')]:
        descriptor = quick[address]['descriptor']
        assert descriptor['automatic_alignment'] and descriptor['calculated_origin'] is None
        assert descriptor['calculation']['refs'][0].startswith('油交接班表!' + source_col)
    with database.connect() as conn:
        assert json.loads(conn.execute('SELECT payload_json FROM financial_day_facts').fetchone()[0]) == saved

    draft = deepcopy(view['data'])
    draft['sales_price_rows'][0]['net_liters'] = '150'
    manual = service.save(station, DAY, draft, view['revision'], '手动修改快报',
                          report_scope='sales', expected_report_token=view['report_tokens']['sales'])
    assert not manual['sales_follow_handover']
    assert manual['data']['sales_price_rows'][0]['net_liters'] == '150'
    assert manual['data']['price_tiers'][0]['net_liters'] == '156.07'
