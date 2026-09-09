"""Keep the first report-service extraction from drifting back into HTTP."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_http_does_not_import_report_internals():
    tree = ast.parse((ROOT / "src/petrol_station_app/app.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in {"reports", "report_models"}:
            assert node.module != "report_models", "Model composition belongs in report_service"
            assert all(not name.name.startswith("_") for name in node.names)


def test_report_service_has_no_http_or_app_dependency():
    tree = ast.parse((ROOT / "src/petrol_station_app/report_service.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"app", "fastapi", "starlette"}
        if isinstance(node, ast.Import):
            assert not any(name.name.startswith(("fastapi", "starlette")) for name in node.names)
