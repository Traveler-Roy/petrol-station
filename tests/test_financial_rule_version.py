import sqlite3

import pytest

from petrol_station_app import database, migrations, paths
from petrol_station_app.financial_rules import GENERATED_FINANCIAL_RULE_VERSION
from petrol_station_app.report_batch_query_service import ReportBatchQueryService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService


@pytest.fixture
def archived(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    database.ensure_runtime_dirs()
    report = paths.reports_dir() / "old" / "sales.xlsx"
    report.parent.mkdir(parents=True)
    report.write_bytes(b"legacy report content")
    batch_id = ReportBatchWorkflowService().record("2026-09-01", {"sales": report}, "测试站", "orders_only")
    return batch_id, report


def test_new_batches_have_explicit_implemented_rule_identity(archived):
    _, report = archived
    history = ReportBatchQueryService().history("测试站")
    assert history[0]["financial_rule_version"] == GENERATED_FINANCIAL_RULE_VERSION
    assert history[0]["financial_rule_label"] == GENERATED_FINANCIAL_RULE_VERSION
    assert ReportBatchQueryService().registered_report_file(report.name, "测试站") == report


def test_financial_version_mismatch_blocks_both_download_paths(archived):
    batch_id, report = archived
    with database.connect() as connection:
        connection.execute("UPDATE report_batches SET financial_rule_version='different-rule' WHERE id=?", (batch_id,))
    query = ReportBatchQueryService()
    assert query.history("测试站")[0]["needs_regeneration"]
    assert query.latest_for_business_days("测试站", ["2026-09-01"])["2026-09-01"]["financial_rule_stale"]
    with pytest.raises(ValueError, match="旧财务口径"):
        query.registered_report_file(report.name, "测试站")
    assert query.resolve_registered_file(report, "测试站") is None
    assert report.read_bytes() == b"legacy report content"


def test_schema11_invalidates_legacy_batches_without_deleting_files(archived):
    _, report = archived
    with sqlite3.connect(paths.database_path()) as connection:
        connection.execute("UPDATE report_batches SET financial_rule_version='orders-v1'")
        connection.execute("DELETE FROM schema_migrations WHERE version>=11")
        connection.execute("INSERT INTO customer_intelligence_state VALUES ('测试站', 'old', '')")
    database.invalidate_database_initialization()
    database.upgrade_database()
    history = ReportBatchQueryService().history("测试站")
    assert history[0]["needs_regeneration"]
    assert history[0]["financial_rule_version"] == "orders-v1"
    assert report.read_bytes() == b"legacy report content"
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM customer_intelligence_state").fetchone()[0] == 0
        assert migrations.schema_version(connection) == migrations.CURRENT_SCHEMA_VERSION


def test_workbooks_identify_actual_financial_rule_in_properties_and_print_footer(tmp_path):
    from openpyxl import Workbook, load_workbook
    from petrol_station_app.excel_renderer import save_workbook

    workbook = Workbook()
    workbook.active["A1"] = 0
    workbook.create_sheet("第二页")
    path = save_workbook(workbook, tmp_path / "report.xlsx")
    saved = load_workbook(path)
    assert GENERATED_FINANCIAL_RULE_VERSION in saved.properties.subject
    assert "旧口径" not in saved.properties.subject
    assert saved.active["A1"].value == 0
    assert all(GENERATED_FINANCIAL_RULE_VERSION in sheet.oddFooter.left.text for sheet in saved)


def test_orders_v1_archives_keep_label_and_file_but_cannot_be_downloaded_as_v2(archived):
    batch_id, report = archived
    with database.connect() as connection:
        connection.execute("UPDATE report_batches SET financial_rule_version='orders-v1' WHERE id=?", (batch_id,))
    query = ReportBatchQueryService()
    old = query.history('测试站')[0]
    assert old['financial_rule_version'] == 'orders-v1'
    assert old['financial_rule_label'] == '旧口径（订单）'
    assert old['financial_rule_stale'] and old['needs_regeneration']
    with pytest.raises(ValueError, match='旧财务口径'):
        query.registered_report_file(report.name, '测试站')
    assert query.resolve_registered_file(report, '测试站') is None
    assert report.read_bytes() == b'legacy report content'


def test_old_pump_amount_reports_are_preserved_but_need_regeneration(archived):
    batch_id, report = archived
    with database.connect() as connection:
        connection.execute("UPDATE report_batches SET financial_rule_version='pump-settlement-v2' WHERE id=?", (batch_id,))
    query = ReportBatchQueryService()
    old = query.history('测试站')[0]
    assert old['financial_rule_stale'] and old['needs_regeneration']
    with pytest.raises(ValueError, match='旧财务口径'):
        query.registered_report_file(report.name, '测试站')
    assert report.read_bytes() == b'legacy report content'
