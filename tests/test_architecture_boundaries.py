"""Keep the first report-service extraction from drifting back into HTTP."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "petrol_station_app"


def _source_modules():
    return sorted(path for path in SRC.glob("*.py"))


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


def test_http_does_not_import_report_internals():
    tree = ast.parse((ROOT / "src/petrol_station_app/app.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in {"reports", "report_models"}:
            assert node.module != "report_models", "Model composition belongs in report_service"
            assert all(not name.name.startswith("_") for name in node.names)


def test_app_imports_only_the_export_entrypoint_from_reports():
    tree = ast.parse((ROOT / "src/petrol_station_app/app.py").read_text(encoding="utf-8"))
    report_imports = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "reports"
    ]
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
    assert definitions <= {"_write_sales_report", "_write_payment_report", "_write_shift_report", "generate_reports"}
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
_SQL_INFRA_MODULES = {"migrations", "database", "database_schema", "analytics_cache", "backup_service"}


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
