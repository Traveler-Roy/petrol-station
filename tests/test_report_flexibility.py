from decimal import Decimal
from datetime import datetime
from pathlib import Path
from openpyxl import load_workbook
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.financial_display import available_view
from test_financial_fact_service import station, data


def cells(sheet):
    return {c['address']: c for row in sheet['rows'] for c in row['cells']}


def test_incomplete_saved_data_can_generate_without_claiming_confirmation(station):
    facts=data();facts['confirmed']=False
    facts['settlements'][0]['non_oil_sales']=None
    FinancialFactService().save(station,'2026-09-30',facts,0,'报表原格保存')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    result=ReportApplicationService().generate(station,'2026-09-30','formal',{},None)
    assert result['mode']=='preview' and result['warnings']
    assert not FinancialFactService().view(station,'2026-09-30')['data']['confirmed']
    for file in result['files']:
        key={'sales_daily':'sales','payment_detail':'payment','shift_handover':'handover'}[file['type']]
        book=load_workbook(Path(file['path']),data_only=True)
        for sheet in preview['printable_sheets'][key]:
            if sheet.get('editing_only'):
                assert sheet['name'] not in book.sheetnames
                continue
            for address,cell in cells(sheet).items():
                value=book[sheet['name']][address].value
                if isinstance(value,datetime): value=value.strftime('%Y年%m月%d日')
                if isinstance(value,(int,float)) and cell['value'] is not None:
                    assert abs(Decimal(str(value))-Decimal(str(cell['value'])))<Decimal('0.000001')
                else: assert value==cell['value'],(sheet['name'],address)
            assert '资料未完整' in book[sheet['name']].oddFooter.right.text
        book.close()


def test_handover_includes_four_readonly_amount_columns_and_recalculates(station):
    facts=data();facts['confirmed']=False
    facts['price_tiers'][0]['report_channels']={'cash':'1','member':'2','bank':'3','third_party':'4'}
    facts['price_tiers'][0]['unit_price']='7.125'
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=facts)
    sheet=preview['printable_sheets']['handover'][0];c=cells(sheet)
    assert len(sheet['widths'])==13
    for address,value in [('J19','7.13'),('K19','21.38'),('L19','28.50'),('M19','14.25')]:
        assert Decimal(str(c[address]['value']))==Decimal(value)
        assert 'fact_target' not in c[address]['descriptor']
    facts['price_tiers'][0]['report_channels']['member']='4'
    c=cells(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=facts)['printable_sheets']['handover'][0])
    assert Decimal(str(c['M19']['value']))==Decimal('28.50')


def test_dashboard_shows_available_reference_without_confirmation(station):
    facts=data();facts['confirmed']=False;facts['settlements'][0]['non_oil_sales']=None
    FinancialFactService().save(station,'2026-09-30',facts,0,'报表原格保存')
    original=FinancialFactService().view(station,'2026-09-30')
    view=available_view(original)
    assert Decimal(view['settlement']['metrics']['fuel_settlement']['value'])==100
    assert view['settlement']['metrics']['fuel_settlement']['status']=='reference'
    assert not view['settlement']['can_generate']
    assert original['settlement']['metrics']['fuel_settlement']['value'] is None


def test_cumulative_anchor_and_receivables_survive_save_and_keep_cash_separate(station):
    service=FinancialFactService()
    facts=data();facts.update(cumulative_before_92='242.3317125',payment_non_oil_receivable='891.70')
    saved=service.save(station,'2026-09-30',facts,0,'报表原格保存')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    summary=cells(preview['printable_sheets']['sales'][0]);quick=cells(preview['printable_sheets']['sales'][1])
    # 10 litres × effective density; cumulative preserves original precision.
    density=Decimal(str(preview['sales']['meta']['density_by_oil']['92#']))
    expected=Decimal('242.3317125')+10*density/1000
    assert Decimal(str(summary['G3']['value']))==expected
    assert Decimal(str(quick['H3']['value']))==expected
    assert quick['H3']['display']==f'{expected:.2f}'
    payment=cells(preview['printable_sheets']['payment'][0])
    assert Decimal(str(payment['C5']['value']))==120
    assert Decimal(str(payment['P5']['value']))==120
    assert Decimal(str(payment['C6']['value']))==0
    assert 'fact_target' not in payment['C6']['descriptor']
    assert saved['data']['payment_non_oil_receivable']=='891.70'
    assert Decimal(str(payment['C8']['value']))==220
    assert 'fact_target' not in payment['C4']['descriptor']
    assert 'fact_target' not in payment['C8']['descriptor']
    assert payment['C5']['descriptor']['fact_target']['field']=='payment_recharge_receivable'
    assert saved['settlement']['metrics']['recharge_principal']['value']=='100.00'
    facts['payment_recharge_receivable']='121'
    service.save(station,'2026-09-30',facts,saved['revision'],'报表原格保存')
    changed=cells(BusinessDayApplicationService().report_preview(station,'2026-09-30')['printable_sheets']['payment'][0])
    assert Decimal(str(changed['C5']['value']))==121
    assert Decimal(str(changed['Q5']['value']))==1
    assert Decimal(str(changed['P5']['value']))==120


def test_cumulative_requires_baseline_and_contiguous_history(station):
    service=FinancialFactService();facts=data()
    service.save(station,'2026-09-29',facts,0,'原格保存')
    assert cells(BusinessDayApplicationService().report_preview(station,'2026-09-29')['printable_sheets']['sales'][0])['G3']['value'] is None
    facts['cumulative_before_92']='200'
    service.save(station,'2026-09-29',facts,1,'补录累计')
    service.save(station,'2026-09-30',data(),0,'原格保存')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    density=Decimal(str(preview['sales']['meta']['density_by_oil']['92#']))
    assert Decimal(str(cells(preview['printable_sheets']['sales'][0])['G3']['value']))==200+20*density/1000


def test_formal_volume_difference_requires_explicit_current_confirmation(station):
    import json
    import pytest
    from petrol_station_app.report_application_service import ReportApplicationError
    day = '2026-09-30'
    facts = data()
    facts['price_tiers'][0]['net_liters'] = '10.04'
    service = FinancialFactService()
    service.save(station, day, facts, 0, '核对后调整')
    saved = service.view(station, day)
    ready = service.readiness(station, day)
    revision = ready['source_revision']
    difference, = ready['confirmable_volume_differences']
    assert (difference['oil'], difference['pump_net_liters'], difference['allocated_liters'],
            difference['difference_liters']) == ('92#', '10', '10.04', '+0.04')

    generate = ReportApplicationService().generate
    preview = generate(station, day, 'formal', {}, None, revision)
    assert preview['mode'] == 'preview'
    for invalid_revision in (None, revision - 1):
        with pytest.raises(ReportApplicationError) as exc:
            generate(station, day, 'formal', {}, None, invalid_revision, accept_volume_difference=True)
        assert exc.value.status_code == 409
    formal = generate(station, day, 'formal', {}, None, revision, accept_volume_difference=True)
    assert formal['mode'] == 'formal'
    manifest = json.loads(Path(formal['manifest_path']).read_text(encoding='utf-8'))
    assert manifest['volume_difference_confirmation'] == {'source_revision': revision, 'differences': [difference]}
    assert not manifest['report_readiness']['can_generate']
    for file in formal['files']:
        book = load_workbook(file['path'], data_only=True)
        for sheet in book:
            assert '92# +0.04' in sheet.oddFooter.right.text
        if file['type'] == 'shift_handover':
            assert Decimal(str(book.active['D19'].value)) == Decimal('10.04')
        book.close()
    assert service.view(station, day)['data'] == saved['data']


def test_other_missing_inputs_cannot_be_accepted_as_a_volume_difference(station):
    import json
    day = '2026-09-30'
    facts = data()
    facts['price_tiers'][0]['net_liters'] = '9.96'
    service = FinancialFactService()
    facts['settlements'][0]['fuel_sales'] = None
    service.save(station, day, facts, 0, '暂缺收款')
    ready = service.readiness(station, day)
    assert not ready['confirmable_volume_differences']
    assert any(item.get('difference_liters') == '-0.04' for item in ready['missing_items'])
    result = ReportApplicationService().generate(station, day, 'formal', {}, None, ready['source_revision'],
                                                accept_volume_difference=True)
    assert result['mode'] == 'preview'
    assert 'volume_difference_confirmation' not in json.loads(Path(result['manifest_path']).read_text(encoding='utf-8'))
    facts['settlements'][0]['fuel_sales'] = '80'
    facts['price_tiers'][0]['oil'] = '95#'
    service.save(station, day, facts, 1, '两油品各缺一侧读数')
    ready = service.readiness(station, day)
    assert {item['code'] for item in ready['missing_items']} == {'price_volume_mismatch'}
    assert not ready['confirmable_volume_differences']


def test_analytics_recognizes_only_current_formal_volume_acknowledgement(station):
    from petrol_station_app.analytics_query_service import AnalyticsQueryService
    from petrol_station_app.operational_analysis_service import OperationalAnalysisService
    day = '2026-09-29'
    service = FinancialFactService()
    facts = data()
    facts['price_tiers'][0]['net_liters'] = '10.04'
    saved = service.save(station, day, facts, 0, '价档核对')
    revision = saved['source_revision']
    generate = ReportApplicationService().generate
    query = AnalyticsQueryService()
    def dashboard():
        return query.load_selected_day(station, day)['current_day_summary']
    def compare():
        return OperationalAnalysisService().compare(station, day, day, day, day)['current']
    generate(station, day, 'preview', {}, None, revision)
    assert dashboard()['completeness']['unconfirmed_days'] == [day]
    issued = generate(station, day, 'formal', {}, None, revision, accept_volume_difference=True)
    manifest = Path(issued['manifest_path'])
    archived = manifest.rename(manifest.with_suffix('.test'))
    summary = dashboard()
    period = compare()
    for result in (summary, period):
        status = result['completeness']
        assert not status['complete'] and status['unconfirmed_days'] == []
        assert status['accepted_volume_difference_days'] == [day]
    assert period['oil_metrics']['92#']['net_liters'] == '10'
    assert period['oil_metrics']['92#']['receivable'] is None
    assert summary['metrics']['volume_liters']['status'] == 'confirmed'
    assert summary['metrics']['fuel_gross_amount']['status'] == 'missing'
    service.save(station, '2026-09-30', data(), 0, '后续业务日')
    assert compare()['completeness']['accepted_volume_difference_days'] == [day]
    # beta.38 stored only the manifest. Exercise its read path on this isolated copy.
    archived.rename(manifest)
    from petrol_station_app.database import connect
    with connect() as connection:
        connection.execute("DELETE FROM business_fact_revisions WHERE object_type='report_volume_confirmation'")
    assert compare()['completeness']['accepted_volume_difference_days'] == [day]
    facts['price_tiers'][0]['net_liters'] = '10.05'
    service.save(station, day, facts, saved['revision'], '再次修订')
    assert dashboard()['completeness']['unconfirmed_days'] == [day]
    assert not compare()['completeness']['accepted_volume_difference_days']
