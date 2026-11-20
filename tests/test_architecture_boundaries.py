"""Architecture boundaries for the assembled FastAPI application and routers."""
import ast
import importlib
import re
from pathlib import Path

from fastapi.routing import APIRoute

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "petrol_station_app"


def _source_modules():
    return sorted(path for path in SRC.rglob("*.py"))


def _module_tree(path: Path):
    return ast.parse(path.read_text(encoding="utf-8"))


def _imported_module_names(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.add(node.module.rsplit(".", 1)[-1])
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.rsplit(".", 1)[-1])
    return names


def test_report_router_only_adapts_http_and_does_not_import_report_internals():
    tree = ast.parse((ROOT / "src/petrol_station_app/routers/reports.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"reports", "report_models", "report_batch_query_service"}


def test_app_assembly_and_report_router_do_not_import_report_writers_directly():
    app_tree = ast.parse((ROOT / "src/petrol_station_app/app.py").read_text(encoding="utf-8"))
    assert not [
        node for node in ast.walk(app_tree)
        if isinstance(node, ast.ImportFrom) and node.module == "reports"
    ]

    router_tree = ast.parse((ROOT / "src/petrol_station_app/routers/reports.py").read_text(encoding="utf-8"))
    assert not [node for node in ast.walk(router_tree) if isinstance(node, ast.ImportFrom) and node.module == "reports"]
    application_tree = ast.parse((ROOT / "src/petrol_station_app/report_application_service.py").read_text(encoding="utf-8"))
    report_imports = [node for node in ast.walk(application_tree) if isinstance(node, ast.ImportFrom) and node.module == "reports"]
    assert len(report_imports) == 1
    assert [name.name for name in report_imports[0].names] == ["generate_reports"]


def test_report_service_has_no_http_or_app_dependency():
    tree = ast.parse((ROOT / "src/petrol_station_app/report_service.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "fastapi", "starlette"}
        if isinstance(node, ast.Import):
            assert not any(name.name.startswith(("fastapi", "starlette")) for name in node.names)


def test_preview_and_service_use_public_report_calculations_not_report_internals():
    """Calculations are shared facts; reports.py is only the export entrypoint."""
    for filename in ("report_service.py", "report_models.py"):
        tree = ast.parse((ROOT / "src/petrol_station_app" / filename).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "reports":
                assert all(not name.name.startswith("_") for name in node.names)
        assert "report_calculations" in (ROOT / "src/petrol_station_app" / filename).read_text(encoding="utf-8")


def test_report_writer_has_no_duplicated_calculation_or_storage_dependency():
    tree = ast.parse((ROOT / "src/petrol_station_app/reports.py").read_text(encoding="utf-8"))
    definitions = {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert definitions <= {"_write_sales_report", "_write_payment_report", "_write_shift_report", "_write_confirmed_reports", "confirmed_report_documents", "generate_reports"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"storage", "business_days", "order_status"}


def test_calculations_remain_free_of_http_excel_and_file_output():
    tree = ast.parse((ROOT / "src/petrol_station_app/report_calculations.py").read_text(encoding="utf-8"))
    forbidden_modules = {"storage", "fastapi", "starlette", "openpyxl", "pathlib"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in forbidden_modules
        if isinstance(node, ast.Import):
            assert not any(name.name.split(".")[0] in forbidden_modules for name in node.names)


def test_report_tests_do_not_import_reports_private_helpers():
    for path in (ROOT / "tests").glob("test*report*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "petrol_station_app.reports":
                assert all(not name.name.startswith("_") for name in node.names), path.name


def test_station_settings_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/station_settings_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "StationSettingsRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_report_generation_freezes_one_station_configuration_snapshot_before_batch_creation():
    """A scheduled version may turn due while rendering, so `begin` cannot re-resolve it."""
    application_tree = _module_tree(SRC / "report_application_service.py")
    application_source = (SRC / "report_application_service.py").read_text(encoding="utf-8")
    assert "runtime_configuration_snapshot_for_station" in application_source
    begin_calls = [
        node
        for node in ast.walk(application_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "begin"
    ]
    assert any(
        any(keyword.arg == "station_config_version_id" for keyword in call.keywords)
        for call in begin_calls
    )

    workflow_tree = _module_tree(SRC / "report_batch_workflow_service.py")
    workflow = next(
        node
        for node in workflow_tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ReportBatchWorkflowService"
    )
    begin = next(node for node in workflow.body if isinstance(node, ast.FunctionDef) and node.name == "begin")
    calls = {
        node.func.attr
        for node in ast.walk(begin)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "effective_config_version_id" not in calls


def test_customer_followup_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/customer_followup_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CustomerFollowupRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_operation_log_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/operation_log_repository.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "OperationLogRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_upload_record_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/upload_record_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "UploadRecordRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_business_day_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/business_day_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "BusinessDayQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_business_day_workflow_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/business_day_workflow_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "BusinessDayWorkflowRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_reference_import_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/reference_import_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ReferenceImportRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_order_record_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/order_record_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "OrderRecordQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_manual_supplement_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/manual_supplement_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ManualSupplementQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_manual_supplement_write_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/manual_supplement_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ManualSupplementWriteRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_shift_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/shift_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ShiftQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_shift_report_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/shift_report_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ShiftReportQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_order_import_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/order_import_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "OrderImportQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_shift_workflow_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/shift_workflow_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ShiftWorkflowRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_shift_report_import_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/shift_report_import_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ShiftReportImportRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_report_batch_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/report_batch_repository.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ReportBatchRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_order_import_workflow_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/order_import_workflow_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "OrderImportWorkflowRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_customer_metrics_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/customer_metrics_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CustomerMetricsRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_revision_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/revision_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "RevisionRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_business_day_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/business_day_repository.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "BusinessDayRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_report_batch_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/report_batch_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ReportBatchQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


def test_station_data_query_repository_does_not_own_transactions():
    tree = ast.parse((ROOT / "src/petrol_station_app/station_data_query_service.py").read_text(encoding="utf-8"))
    repository = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "StationDataQueryRepository"
    )
    calls = {
        node.func.attr
        for node in ast.walk(repository)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit" not in calls
    assert "rollback" not in calls


# --- storage.py 拆分后的架构护栏（第 4 项整改） ---


def test_no_production_module_imports_storage():
    """storage.py 已删除；任何重新引入的 import 都会在运行前被本测试拦下。"""
    for path in _source_modules():
        names = _imported_module_names(_module_tree(path))
        assert "storage" not in names, f"{path.name} must not import the deleted storage facade"


def test_no_repository_class_owns_transactions():
    """所有 *Repository 类都不得调用 commit/rollback；事务归 Service 或数据库基础设施。"""
    offenders = []
    for path in _source_modules():
        tree = _module_tree(path)
        for node in tree.body:
            if not (isinstance(node, ast.ClassDef) and node.name.endswith("Repository")):
                continue
            calls = {
                call.func.attr
                for call in ast.walk(node)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            }
            if calls & {"commit", "rollback"}:
                offenders.append(f"{path.name}:{node.name}")
    assert not offenders, f"Repositories must not own transactions: {offenders}"


_SQL_CALLS = {"execute", "executemany", "executescript"}
# 明确的数据库基础设施模块：版本化迁移、连接/启动、基础结构与触发器、
# 分析缓存的修订签名（缓存失效探测，非业务口径）、完整备份对快照库的只读校验。
_SQL_INFRA_MODULES = {"migrations", "database", "database_schema", "database_constraints", "analytics_cache", "backup_service"}


def test_direct_sql_only_in_repositories_or_db_infrastructure():
    """业务 SQL 只允许存在于 *Repository 类或明确的数据库基础设施模块。"""
    offenders = []
    for path in _source_modules():
        module = path.stem
        tree = _module_tree(path)
        for class_node in [node for node in tree.body if isinstance(node, ast.ClassDef)]:
            for call in ast.walk(class_node):
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr in _SQL_CALLS
                ):
                    if not class_node.name.endswith("Repository"):
                        offenders.append(f"{path.name}:{class_node.name}.{call.func.attr}")
        top_level_calls = [
            call
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for call in ast.walk(node)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in _SQL_CALLS
        ]
        for call in top_level_calls:
            if module not in _SQL_INFRA_MODULES:
                offenders.append(f"{path.name}:function.{call.func.attr}")
    assert not offenders, f"Direct SQL outside repositories/DB infra: {offenders}"


def test_app_assembly_layer_has_no_direct_sql():
    """HTTP 组装层不得直接执行 SQL；只能调用 Service/Repository 方法。"""
    tree = _module_tree(SRC / "app.py")
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _SQL_CALLS
    ]
    assert not calls, "app.py must not execute SQL directly"


def test_app_imports_services_not_repositories():
    """生产组装层依赖领域 Service，而不是 Repository 类。"""
    tree = _module_tree(SRC / "app.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                assert not alias.name.endswith("Repository"), (
                    f"app.py must import services, not repositories ({alias.name})"
                )


# Reviewed route contract. Includes desktop leases, price/return services, tank
# confirmation and atomic report saves added since the original router split.
_API_ROUTE_BASELINE = (
    ("/api/system/history-protection", "GET", "get_history_protection"),
    ("/api/system/history-protection", "PUT", "put_history_protection"),
    ("/api/health", "GET", "health"),
    ("/api/system/open-data-dir", "POST", "open_data_dir"),
    ("/api/system/create-full-backup", "POST", "create_full_backup_endpoint"),
    ("/api/settings/station", "GET", "get_station_settings"),
    ("/api/settings/station", "PUT", "put_station_settings"),
    ("/api/settings/stations", "POST", "add_station"),
    ("/api/settings/active-station", "PUT", "activate_station"),
    ("/api/settings/rebuild-order-business-days", "POST", "rebuild_order_business_days_endpoint"),
    ("/api/settings/order-business-days-source", "GET", "order_business_days_source_endpoint"),
    ("/api/settings/stations", "GET", "list_stations"),
    ("/api/settings/stations/{name}", "DELETE", "delete_station"),
    ("/api/desktop/session", "GET", "browser_session"),
    ("/api/desktop/session/{client_id}/close", "POST", "close_browser_page"),
    ("/api/startup", "GET", "get_startup"),
    ("/api/startup", "POST", "change_startup"),
    ("/api/orders/validate", "POST", "validate_order_upload"),
    ("/api/orders/import", "POST", "import_order_files"),
    ("/api/shift-reports/import", "POST", "import_shift_report_files"),
    ("/api/references/import", "POST", "import_customer_references"),
    ("/api/smart-import/preview", "POST", "smart_import_preview"),
    ("/api/smart-import/commit", "POST", "smart_import_commit"),
    ("/api/smart-import/previews/{preview_id}", "DELETE", "cancel_smart_import_preview"),
    ("/api/business-days", "GET", "list_business_days"),
    ("/api/business-day-history", "GET", "get_business_day_history"),
    ("/api/imports", "GET", "list_imports"),
    ("/api/imports/{batch_id}", "DELETE", "delete_import"),
    ("/api/business-days/{business_date}/daily-prices", "GET", "get_daily_prices"),
    ("/api/business-days/{business_date}/daily-prices/preview", "POST", "preview_daily_prices"),
    ("/api/business-days/{business_date}/daily-prices", "PUT", "save_daily_prices"),
    ("/api/business-days/{business_date}/daily-returns", "GET", "get_daily_returns"),
    ("/api/business-days/{business_date}/daily-returns", "PUT", "save_daily_returns"),
    ("/api/business-days/{business_date}", "GET", "get_business_day"),
    ("/api/business-days/{business_date}/history-detail", "GET", "get_business_day_history_detail"),
    ("/api/business-days/{business_date}/revisions", "GET", "get_business_day_revisions"),
    ("/api/business-days/{business_date}/confirm-shift-report", "POST", "confirm_shift_report_endpoint"),
    ("/api/business-days/{business_date}/skip-shift-report", "POST", "skip_shift_report_endpoint"),
    ("/api/business-days/{business_date}/supplements", "GET", "get_manual_supplements"),
    ("/api/business-days/{business_date}/supplements/{category}", "PUT", "put_manual_supplement"),
    ("/api/business-days/{business_date}/supplements/{category}", "DELETE", "delete_manual_supplement_endpoint"),
    ("/api/shifts/{business_date}", "GET", "get_shift"),
    ("/api/shifts/{business_date}/previous-closing", "GET", "get_previous_tank_closing"),
    ("/api/shifts/{business_date}/confirm-tank-closing", "POST", "confirm_tank_closing_endpoint"),
    ("/api/shifts/{business_date}/draft", "PUT", "save_shift_draft_endpoint"),
    ("/api/shifts/{business_date}/handover", "PUT", "submit_shift_handover"),
    ("/api/shifts/{business_date}/takeover", "POST", "submit_shift_takeover"),
    ("/api/shifts/{business_date}/return", "POST", "return_shift_handover_endpoint"),
    ("/api/dashboard/current", "GET", "dashboard_current"),
    ("/api/dashboard/days", "GET", "dashboard_days"),
    ("/api/dashboard/day/{business_date}", "GET", "dashboard_day"),
    ("/api/business-days/{business_date}/report-preview", "GET", "get_report_preview"),
    ("/api/business-days/{business_date}/mutation-permissions", "GET", "get_business_day_mutation_permissions"),
    ("/api/business-days/{business_date}/report-draft-preview", "POST", "preview_report_draft"),
    ("/api/business-days/{business_date}/report-readiness", "GET", "get_report_readiness"),
    ("/api/business-days/{business_date}/financial-facts", "GET", "get_financial_facts"),
    ("/api/business-days/{business_date}/report-order-sources", "GET", "get_report_order_sources"),
    ("/api/business-days/{business_date}/financial-facts", "PUT", "put_financial_facts"),
    ("/api/settlement-channels", "GET", "get_settlement_channels"),
    ("/api/settlement-channels/{channel_id}", "PUT", "put_settlement_channel"),
    ("/api/business-days/{business_date}/refund-events", "POST", "create_refund_event"),
    ("/api/business-days/{business_date}/refund-events/{event_key}", "PUT", "update_refund_event"),
    ("/api/business-days/{business_date}/report-save", "POST", "save_report_endpoint"),
    ("/api/financial-maintenance/save", "POST", "save_financial_maintenance"),
    ("/api/reports/generate", "POST", "generate_report_files"),
    ("/api/reports/download/{upload_id}/{filename}", "GET", "download_report"),
    ("/api/reports/file/{batch_id}/{filename}", "GET", "download_report_file"),
    ("/api/reports/history", "GET", "list_report_history"),
    ("/api/logs", "GET", "list_operation_logs"),
    ("/api/analytics/overview", "GET", "analytics_v2_overview"),
    ("/api/analytics/period-comparison", "GET", "period_comparison"),
    ("/api/analytics/year-over-year", "GET", "year_over_year"),
    ("/api/analytics/monthly-targets/{month}", "GET", "monthly_target"),
    ("/api/analytics/monthly-targets/{month}", "PUT", "save_monthly_target"),
    ("/api/analytics/monthly-target-progress", "GET", "monthly_target_progress"),
    ("/api/analytics/crew-mappings", "GET", "crew_mappings"),
    ("/api/analytics/crew-mappings/{mapping_id}", "PUT", "save_crew_mapping"),
    ("/api/analytics/crew-results", "GET", "crew_results"),
    ("/api/analytics/customer-actions", "GET", "analytics_customer_actions"),
    ("/api/analytics/customer-search", "GET", "analytics_customer_search"),
    ("/api/analytics/customers", "GET", "analytics_v2_customers"),
    ("/api/analytics/customers/{customer_id:path}", "GET", "analytics_v2_customer_detail"),
    ("/api/analytics/customers/{customer_id:path}/followups", "POST", "create_customer_followup"),
    ("/api/customer-identities/pending", "GET", "pending_customer_identities"),
    ("/api/customer-identities/followups/{followup_id}/link", "POST", "link_customer_followup"),
    ("/api/customer-identities/{customer_key}/flags", "PUT", "update_customer_identity_flags"),
    ("/api/refund-evidence", "GET", "list_pending_refund_evidence"),
    ("/api/refund-evidence/{evidence_key}", "PUT", "reconcile_refund_evidence"),
)


def _api_routes():
    application = importlib.import_module("petrol_station_app.app").app
    return [
        (route.path, method, route.name, route)
        for route in application.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    ]


def test_app_is_assembly_only_and_uses_domain_routers():
    tree = _module_tree(SRC / "app.py")
    route_decorators = [
        decorator for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for decorator in node.decorator_list
        if isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr in {"get", "post", "put", "delete", "patch", "api_route"}
    ]
    assert not route_decorators, "app.py must not define business API routes"
    includes = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include_router"
    ]
    assert [ast.unparse(call.args[0]) for call in includes] == [
        'system.router', 'desktop_router', 'startup.router', 'imports.router', 'business_days.overview_router',
        'imports.history_router', 'business_days.router', 'reports.router', 'system.logs_router',
        'analytics.router', 'customers.router', 'refund_evidence.router',
    ]


def test_router_modules_are_independently_importable_and_free_of_sql_or_repositories():
    modules = ("system", "imports", "business_days", "reports", "analytics", "customers", "refund_evidence")
    for module in modules:
        importlib.import_module(f"petrol_station_app.routers.{module}")
    for path in (SRC / "routers").glob("*.py"):
        tree = _module_tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert all(not alias.name.endswith("Repository") for alias in node.names), path.name
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in _SQL_CALLS, path.name


def test_station_settings_router_stays_above_configuration_persistence():
    """The legacy HTTP shape is an adapter, never a route-level SQL shortcut."""
    tree = _module_tree(SRC / "routers" / "system.py")
    imports = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    ]
    assert "StationSettingsRepository" not in imports
    assert not [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in _SQL_CALLS
    ]


def test_compatibility_settings_save_cannot_reuse_station_delete_path():
    """A full legacy JSON PUT must never become an unguarded station delete."""
    tree = _module_tree(SRC / "station_settings_service.py")
    service = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "StationSettingsService"
    )
    save = next(
        node for node in service.body
        if isinstance(node, ast.FunctionDef) and node.name == "save"
    )
    calls = {
        call.func.attr
        for call in ast.walk(save)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
    }
    assert "delete_station" not in calls

    application = _module_tree(SRC / "station_application_service.py")
    delete = next(
        node for node in ast.walk(application)
        if isinstance(node, ast.FunctionDef) and node.name == "delete_station"
    )
    application_calls = {
        call.func.attr
        for call in ast.walk(delete)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
    }
    assert "remove_station" in application_calls


def test_legacy_station_settings_table_is_isolated_to_configuration_migration_boundary():
    """No new business/infrastructure code may read the retained JSON table."""
    allowed = {"database_schema.py", "migrations.py", "station_settings_service.py"}
    offenders = [
        path.name
        for path in _source_modules()
        if path.name not in allowed
        and re.search(
            r"\b(?:FROM|INTO|UPDATE|TABLE)\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?station_settings\b",
            path.read_text(encoding="utf-8"),
            re.IGNORECASE,
        )
    ]
    assert not offenders, f"Only configuration migration/compatibility code may reference station_settings: {offenders}"


def test_domain_routers_do_not_import_private_symbols_from_peer_routers():
    """Shared behavior must use a public application/service API, never router internals."""
    domains = {"system", "imports", "business_days", "reports", "analytics", "customers", "refund_evidence", "startup"}
    for domain in domains:
        tree = _module_tree(SRC / "routers" / f"{domain}.py")
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            module = node.module or ""
            peer = module.rsplit(".", 1)[-1]
            is_peer_router = peer in domains and (
                node.level == 1 or module.startswith("petrol_station_app.routers.")
            )
            if is_peer_router:
                assert all(not alias.name.startswith("_") for alias in node.names), (
                    f"{domain}.py imports a private symbol from peer router {module!r}"
                )


def test_domain_routers_own_their_endpoint_functions_without_a_central_handler_facade():
    assert not (SRC / "http_handlers.py").exists(), "domain endpoints must not be centralized in http_handlers.py"
    domains = {"system", "imports", "business_days", "reports", "analytics", "customers", "refund_evidence", "startup"}
    decorated_by_module = {}
    for domain in domains:
        tree = _module_tree(SRC / "routers" / f"{domain}.py")
        imported = _imported_module_names(tree)
        assert "http_handlers" not in imported, f"{domain}.py imports the deleted central HTTP facade"
        decorated_by_module[f"petrol_station_app.routers.{domain}"] = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr in {"get", "post", "put", "delete", "patch", "api_route"}
                for decorator in node.decorator_list
            )
        }
    # Desktop lifecycle is infrastructure, not a business-domain facade.
    decorated_by_module['petrol_station_app.desktop_session'] = {'browser_session', 'close_browser_page'}
    for _, _, name, route in _api_routes():
        assert route.endpoint.__module__ in decorated_by_module
        assert route.endpoint.__name__ in decorated_by_module[route.endpoint.__module__]


def test_fastapi_route_table_openapi_and_route_order_match_reviewed_contract():
    routes = _api_routes()
    actual = [(path, method, name) for path, method, name, _ in routes]
    assert actual == list(_API_ROUTE_BASELINE)
    assert len({(path, method) for path, method, _ in actual}) == len(actual)
    file_downloads = {"download_report", "download_report_file", "browser_session", "close_browser_page"}
    assert all(route.status_code is None for *_, route in routes)
    assert all(
        route.response_model is (None if name in file_downloads else dict)
        for _, _, name, route in routes
    )

    application = importlib.import_module("petrol_station_app.app").app
    schema = application.openapi()
    actual_openapi = {
        (path, method.upper())
        for path, operations in schema["paths"].items()
        for method in operations
        if method.upper() in {"GET", "POST", "PUT", "DELETE", "PATCH"}
    }
    expected_openapi = {
        (re.sub(r":[^}]+(?=})", "", path), method)
        for path, method, _ in _API_ROUTE_BASELINE
    }
    assert actual_openapi == expected_openapi


def test_production_code_does_not_depend_on_deleted_app_private_implementations():
    for path in _source_modules():
        if path.name == "app.py":
            continue
        tree = _module_tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in {"app", "petrol_station_app.app"}:
                assert all(not alias.name.startswith("_") for alias in node.names), path.name


# --- 第 5 项：Router -> Application Service 边界护栏 ---


def test_application_and_workflow_services_have_no_http_dependency():
    """Business orchestration must remain executable without FastAPI/Starlette."""
    service_paths = [
        path for path in _source_modules()
        if path.name.endswith("_service.py") or path.name in {"smart_import.py", "manual_supplement_service.py"}
    ]
    forbidden = {"fastapi", "starlette"}
    offenders = []
    for path in service_paths:
        tree = _module_tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in forbidden:
                offenders.append(path.name)
            elif isinstance(node, ast.Import) and any(alias.name.split(".")[0] in forbidden for alias in node.names):
                offenders.append(path.name)
    assert not offenders, f"services must not import HTTP framework types: {sorted(set(offenders))}"


def test_routers_delegate_business_composition_to_application_services():
    """The previously router-owned workflows must not creep back into adapters."""
    forbidden_by_router = {
        "business_days.py": {
            "build_dashboard_summary", "build_operational_analytics", "ManualSupplementWriteService",
            "OrderRecordQueryService", "build_supplement_requirements", "assemble_report_input",
        },
        "imports.py": {
            "OrderImportWorkflowService", "OrderImportQueryService", "ShiftReportImportService",
            "ReferenceImportService", "create_preview", "load_preview", "parse_customer_reference",
        },
        "customers.py": {"AnalyticsQueryService", "CustomerMetricsService", "CustomerFollowupService"},
        "analytics.py": {"AnalyticsQueryService"},
        "reports.py": {"generate_reports", "ReportBatchWorkflowService", "ReportBatchQueryService"},
        "system.py": {"BusinessDayWorkflowService", "StationDataQueryService", "StationSettingsService"},
    }
    for filename, forbidden in forbidden_by_router.items():
        names = _imported_module_names(_module_tree(SRC / "routers" / filename))
        source = (SRC / "routers" / filename).read_text(encoding="utf-8")
        for symbol in forbidden:
            assert symbol not in source, f"{filename} must delegate {symbol} to an application service"
        assert "Repository" not in " ".join(names), filename


def test_retired_router_business_helpers_are_absent():
    """No compatibility forwards: canonicalization and payload assembly live in services."""
    retired = {
        "business_days.py": {
            "_business_day_payload", "_business_day_report_payload", "_payment_preview",
            "_canonicalize_non_oil_data", "_canonicalize_price_detail_data", "_dashboard_payload",
            "get_shift_payload",
        },
        "imports.py": {"_business_day_summary", "_smart_import_public_item", "_copy_smart_import_source"},
    }
    for filename, symbols in retired.items():
        definitions = {
            node.name for node in _module_tree(SRC / "routers" / filename).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assert not definitions & symbols, f"{filename} retains retired business helpers: {definitions & symbols}"


def test_no_central_application_service_facade_was_added():
    forbidden = {"service.py", "http_handlers.py", "application_service.py"}
    assert not [path for path in SRC.iterdir() if path.name in forbidden]
    application_services = list(SRC.glob("*_application_service.py"))
    assert {path.name for path in application_services} >= {
        "business_day_application_service.py", "customer_application_service.py",
        "order_import_application_service.py", "report_application_service.py",
        "station_application_service.py",
    }


def test_retired_sales_workbench_implementation_is_absent_but_history_is_retained():
    retired = (
        'src/petrol_station_app/sales_workbench.py',
        'src/petrol_station_app/sales_workbench_service.py',
        'frontend/sales-workbench.js', 'frontend/sales-workbench-route.js',
        'frontend/pages/sales-workbench.js',
    )
    assert not [name for name in retired if (ROOT / name).exists()]
    # Retention markers are part of the saved-document contract, not live entrypoints.
    assert 'sales_workbench_origin' in (SRC / 'report_fact_scope.py').read_text()
    assert 'handover_workbench_origin' in (SRC / 'settlement_calculator.py').read_text()


def test_constraint_policy_is_owned_by_database_infrastructure():
    for path in _source_modules():
        if path.stem in _SQL_INFRA_MODULES:
            continue
        assert not re.search(r'PRAGMA\s+foreign_keys\s*=', path.read_text(), re.I), path.name
    # Constraints infrastructure may inspect structural integrity, never CRUD business data.
    tree = _module_tree(SRC / 'database_constraints.py')
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert not re.match(r'\s*(INSERT|UPDATE|DELETE|REPLACE)\b', node.value, re.I)
