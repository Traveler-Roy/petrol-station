"""Acceptance at the real Excel staging boundary, without an HTTP test thread."""
from datetime import date
from hashlib import sha256
import io
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

from petrol_station_app import database
from petrol_station_app.business_date_policy import BusinessDateLockedError, BusinessDatePolicy
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.paths import uploads_dir
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.smart_import import load_preview
from petrol_station_app.smart_import_workflow_service import (
    SmartImportUpload, SmartImportWorkflowError, SmartImportWorkflowService,
)
from station_client import provision_station

OLD = '2026-06-25'
RECENT = '2026-10-07'


class NoBackgroundAnalytics:
    def warm_v2(self, station):
        pass


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'runtime'))
    monkeypatch.setattr(BusinessDatePolicy, '__init__',
        lambda self, today=None: setattr(self, 'today', today or (lambda: date(2026, 10, 8))))
    station = '历史整批验收-' + uuid4().hex
    provision_station(station)
    FinancialFactService().save_channel(station, 'cash', {
        'label': '验收收款', 'kind': 'receipt', 'active': True,
        'display_order': 99, 'keywords': ['验收收款'],
    }, 0, '创建隔离验收渠道')
    return station, SmartImportWorkflowService(NoBackgroundAnalytics()), tmp_path


def row(day, number='F-1', **changes):
    return {'订单号': number, '支付时间': day + ' 10:00:00',
        '支付方式': '验收收款', '应付金额': 10, '实付金额': 10,
        '订单状态': '已支付', '消单状态': '已消单', '枪号': 1,
        '油号': '92#', '油量(升)': 2, **changes}


def excel(rows):
    stream = io.BytesIO()
    with pd.ExcelWriter(stream, engine='openpyxl') as writer:
        pd.DataFrame(rows).to_excel(writer, sheet_name='油品', index=False)
        pd.DataFrame(columns=['订单号', '支付时间', '支付方式', '应付金额', '实付金额']).to_excel(
            writer, sheet_name='加油卡充值', index=False)
    return stream.getvalue()


def preview(scenario, contents):
    station, service, root = scenario
    uploads = []
    for filename, content in contents:
        path = root / (uuid4().hex + Path(filename).suffix)
        path.write_bytes(content)
        uploads.append(SmartImportUpload(filename, path, sha256(content).hexdigest(), len(content)))
    return service.preview(station, None, uploads)


def facts(day):
    return {'business_date': day, 'expected_revision': 0, 'reason': '按隔离原始资料确认',
        'data': {'source': '验收泵码及收款凭证', 'confirmed': True,
            'pumps': [{'oil': '92#', 'gross_liters': '3', 'returned_liters': '1'}],
            'price_tiers': [{'oil': '92#', 'unit_price': '5', 'net_liters': '2'}],
            'settlements': [{'channel_id': 'cash', 'fuel_sales': '10', 'non_oil_sales': '0',
                            'recharge_principal': '0', 'recharge_bonus': '0'}],
            'discount_amount': '0', 'discount_source': '原始资料确认无优惠'}}


def request(p, **changes):
    return {'preview_id': p['preview_id'],
        'selections': [{'file_id': item['id'], 'selected': True} for item in p['files']],
        'expected_revisions': p['expected_revisions'],
        'shift_report_revisions': p['shift_report_revisions'], **changes}


def commit(scenario, p, **changes):
    return scenario[1].commit(request(p, **changes), scenario[0])


def raw_orders(station):
    with database.connect() as connection:
        return [dict(r) for r in connection.execute(
            'SELECT r.id,d.business_date,r.payload_json,r.import_batch_id '
            'FROM order_records r JOIN business_days d ON d.id=r.business_day_id '
            'WHERE d.station_name=? ORDER BY r.id', (station,))]


def assert_empty(station):
    assert raw_orders(station) == []
    with database.connect() as connection:
        for table in ('order_import_batches', 'shift_report_imports', 'financial_day_facts'):
            if table == 'order_import_batches':
                count = connection.execute('SELECT COUNT(*) FROM order_import_batches WHERE station_name=?', (station,)).fetchone()[0]
            else:
                count = connection.execute(
                    'SELECT COUNT(*) FROM ' + table + ' f JOIN business_days d ON d.id=f.business_day_id '
                    'WHERE d.station_name=?', (station,)).fetchone()[0]
            assert count == 0, table
    assert [path for path in uploads_dir().rglob('*.xlsx') if 'previews' not in path.parts] == []


def test_initial_historical_missing_facts_rolls_back_sources_and_retains_preview(scenario):
    p = preview(scenario, [('订单.xlsx', excel([row(OLD)]))])
    assert p['historical_initial_dates'] == [OLD]
    assert raw_orders(scenario[0]) == []
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p)
    assert error.value.detail['code'] == 'historical_batch_incomplete'
    assert any(item['code'] == 'pumps_missing' for item in error.value.detail['days'][0]['missing_items'])
    assert_empty(scenario[0])
    root, manifest = load_preview(p['preview_id'])
    assert root.exists() and manifest['station'] == scenario[0]


def test_initial_complete_history_commits_order_shift_and_financial_facts_then_locks(scenario):
    shift = (Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx').read_bytes()
    p = preview(scenario, [('订单.xlsx', excel([row(OLD)])), ('班报.xlsx', shift)])
    assert [item['kind'] for item in p['files']] == ['order', 'shift_report']
    result = commit(scenario, p, financial_facts=[facts(OLD)])
    assert result['imported_count'] == 2
    assert result['initial_history_dates'] == [OLD]
    assert len(raw_orders(scenario[0])) == 1
    view = FinancialFactService().view(scenario[0], OLD)
    assert view['data']['pumps'][0]['gross_liters'] == '3'
    assert Decimal(view['settlement']['metrics']['net_liters']['value']) == Decimal('2')
    assert FinancialFactService().readiness(scenario[0], OLD)['financial_inputs_complete']
    with pytest.raises(BusinessDateLockedError):
        FinancialFactService().save(scenario[0], OLD, facts(OLD)['data'], 1, '尝试重新修改历史')
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM shift_report_imports').fetchone()[0] == 1


def test_exact_historical_duplicate_is_idempotent_even_after_lock(scenario):
    content = excel([row(OLD)])
    p = preview(scenario, [('原始.xlsx', content)])
    commit(scenario, p, financial_facts=[facts(OLD)])
    before = raw_orders(scenario[0])
    revision = FinancialFactService().view(scenario[0], OLD)['revision']
    repeat = preview(scenario, [('改名重复.xlsx', content)])
    assert repeat['files'][0]['kind'] == 'duplicate'
    result = commit(scenario, repeat)
    assert result['imported_count'] == 0 and result['skipped_count'] == 1
    assert raw_orders(scenario[0]) == before
    assert FinancialFactService().view(scenario[0], OLD)['revision'] == revision


def test_invalid_staged_financial_document_rolls_back_every_source_and_can_retry(scenario):
    p = preview(scenario, [('订单.xlsx', excel([row(OLD)]))])
    bad = facts(OLD)
    bad['data']['price_tiers'][0]['unit_price'] = 'not-money'
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p, financial_facts=[bad])
    assert error.value.detail['code'] == 'batch_import_rolled_back'
    assert_empty(scenario[0])
    assert load_preview(p['preview_id'])[0].exists()
    assert commit(scenario, p, financial_facts=[facts(OLD)])['imported_count'] == 1


def test_batch_containing_locked_mutation_rejects_recent_file_too(scenario):
    first = preview(scenario, [('旧资料.xlsx', excel([row(OLD)]))])
    commit(scenario, first, financial_facts=[facts(OLD)])
    before = raw_orders(scenario[0])
    p = preview(scenario, [('旧日补入.xlsx', excel([row(OLD, 'F-added')])),
                           ('近期.xlsx', excel([row(RECENT, 'F-recent')]))])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p, replacement_reason='整批补入')
    assert error.value.detail['code'] == 'business_date_read_only'
    assert error.value.detail['locked_dates'] == [OLD]
    assert raw_orders(scenario[0]) == before
    assert OrderRecordQueryService().load_business_day_workbook(scenario[0], RECENT) is None
    assert load_preview(p['preview_id'])[0].exists()


def test_saved_append_requires_fresh_reason_and_matching_preview_revision(scenario):
    first = preview(scenario, [('首次.xlsx', excel([row(RECENT)]))])
    commit(scenario, first)
    p = preview(scenario, [('补入.xlsx', excel([row(RECENT, 'F-added')]))])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p)
    assert '原因' in str(error.value.detail)
    assert len(raw_orders(scenario[0])) == 1
    stale = {RECENT: p['expected_revisions'][RECENT] - 1}
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p, replacement_reason='核对新订单', expected_revisions=stale)
    assert '修改' in str(error.value.detail) or '修订' in str(error.value.detail)
    assert len(raw_orders(scenario[0])) == 1
    commit(scenario, p, replacement_reason='核对新增原始订单')
    assert len(raw_orders(scenario[0])) == 2
    audits = RevisionService().fact_history(scenario[0], RECENT)
    assert any(item['reason'] == '核对新增原始订单' and 'before' in item['data'] and 'after' in item['data'] for item in audits)


def test_locked_consumption_refund_snapshot_records_actual_recent_day_without_overwrite(scenario):
    first = preview(scenario, [('消费.xlsx', excel([row(OLD)]))])
    commit(scenario, first, financial_facts=[facts(OLD)])
    before = raw_orders(scenario[0])
    snapshot = row(OLD, 订单状态='部分退款', 实际退款金额=3,
                   退款完成时间=RECENT + ' 10:00:00', 退款渠道='验收收款', 退款流水号='R-01')
    p = preview(scenario, [('退款快照.xlsx', excel([snapshot]))])
    commit(scenario, p)
    assert raw_orders(scenario[0]) == before
    recent = FinancialFactService().view(scenario[0], RECENT)
    assert len(recent['refunds']) == 1
    assert recent['refunds'][0]['amount'] == '3'
    assert recent['refunds'][0]['original_order_record_id'] == before[0]['id']
    assert FinancialFactService().view(scenario[0], OLD)['refunds'] == []
    assert FinancialFactService().view(scenario[0], OLD)['revision'] == 1
    # A different workbook hash with the same sourced refund event is still one event.
    repeated = preview(scenario, [('重复退款.xlsx', excel([snapshot, snapshot]))])
    commit(scenario, repeated)
    assert len(FinancialFactService().view(scenario[0], RECENT)['refunds']) == 1
    assert raw_orders(scenario[0]) == before


def test_refund_snapshot_actual_locked_day_rejects_entire_batch(scenario):
    first = preview(scenario, [('消费.xlsx', excel([row(OLD)]))])
    commit(scenario, first, financial_facts=[facts(OLD)])
    before = raw_orders(scenario[0])
    snapshot = row(OLD, 订单状态='已退款', 实际退款金额=3,
                   退款完成时间='2026-06-26 10:00:00', 退款渠道='验收收款', 退款流水号='R-old')
    p = preview(scenario, [('退款.xlsx', excel([snapshot])), ('近期.xlsx', excel([row(RECENT, 'F-recent')]))])
    with pytest.raises(SmartImportWorkflowError):
        commit(scenario, p)
    assert raw_orders(scenario[0]) == before
    assert FinancialFactService().view(scenario[0], '2026-06-26')['refunds'] == []
    assert OrderRecordQueryService().load_business_day_workbook(scenario[0], RECENT) is None


def test_handover_hint_requires_ack_and_keeps_workbook_together(scenario):
    from petrol_station_app.station_settings_service import StationSettingsService
    boundary = StationSettingsService().runtime_settings_for_station(scenario[0])['business_day_boundary']
    p = preview(scenario, [('交班.xlsx', excel([
        row(RECENT, 'F-at-boundary', 支付时间=RECENT + ' ' + boundary + ':00'),
        row(RECENT, 'F-later'),
    ]))])
    assert p['files'][0]['handover_hints']
    assert p['files'][0]['business_dates'] == [RECENT]
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p)
    assert error.value.status_code == 422 and '10分钟' in str(error.value.detail)
    assert raw_orders(scenario[0]) == []
    selections = [{'file_id': p['files'][0]['id'], 'selected': True, 'confirm_handover_hints': True}]
    result = commit(scenario, p, selections=selections)
    assert result['business_dates'] == [RECENT]
    assert {r['business_date'] for r in raw_orders(scenario[0])} == {RECENT}
    assert len(raw_orders(scenario[0])) == 2


def test_staged_finance_cannot_grant_an_unrelated_historical_day(scenario):
    p = preview(scenario, [('近期.xlsx', excel([row(RECENT)]))])
    with pytest.raises(SmartImportWorkflowError) as error:
        commit(scenario, p, financial_facts=[facts(OLD)])
    assert error.value.status_code == 422 and '本批' in str(error.value.detail)
    assert_empty(scenario[0])
    assert FinancialFactService().view(scenario[0], OLD)['data'] is None


def test_post_commit_cache_failure_keeps_success_and_records_pending_refresh(scenario):
    class FailingBackgroundAnalytics:
        def warm_v2(self, station):
            raise RuntimeError('模拟缓存工作线程启动失败')
    station, _, root = scenario
    service = SmartImportWorkflowService(FailingBackgroundAnalytics())
    isolated = (station, service, root)
    p = preview(isolated, [('近期.xlsx', excel([row(RECENT)]))])
    result = commit(isolated, p)
    assert result['imported_count'] == 1
    assert result['analytics_refresh_pending'] is True
    assert len(raw_orders(station)) == 1
    with pytest.raises(ValueError):
        load_preview(p['preview_id'])
    with database.connect() as connection:
        audit = connection.execute("SELECT detail FROM operation_logs WHERE action=?",
            ('smart_import_analytics_refresh_deferred',)).fetchone()
        assert audit and '导入已完成' in audit[0]
