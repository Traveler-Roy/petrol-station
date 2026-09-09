"""Acceptance tooling must report gaps, not turn them into passing evidence."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]


def load_tool(name):
    spec = spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cell_comparison_uses_display_precision_not_broad_tolerance():
    audit = load_tool("audit_customer_reports")
    assert audit.cell_equal(306.77999999999, 306.78)
    assert not audit.cell_equal(100, 100.01)
    assert not audit.cell_equal(0, None)
    assert not audit.cell_equal(0, "待录入")
    assert not audit.cell_equal(1.0001, 1.0002, 4)
    assert not audit.cell_equal(float("nan"), float("nan"))


def test_missing_numeric_cells_are_explicit_not_skipped():
    audit = load_tool("audit_customer_reports")

    class Sheet:
        name = "销售快报"
        nrows, ncols = 1, 2

        def cell_value(self, row, col):
            return ("未识别业务字段", 123.45)[col]

        def cell_type(self, row, col):
            return 2 if col else 1

    class Reference:
        def sheets(self):
            return [Sheet()]

    generated = Workbook()
    generated.active.title = "销售快报"
    rows = audit.inventory("2026-06-25", "sales_daily", Reference(), generated)
    assert len(rows) == 2
    assert rows[0][4] == "layout_or_note"
    assert rows[1][4] == "unmapped_numeric"
    assert rows[1][5] == 123.45


def test_registered_artifact_has_full_source_and_dependency_identity():
    manifest = json.loads((ROOT / "docs/releases/win7-x86-20260905-audit-remediation1.json").read_text())
    assert len(manifest["source_snapshot_commit"]) == 40
    assert len(manifest["business_source_commit"]) == 40
    assert len(manifest["artifact"]["sha256"]) == 64
    assert manifest["artifact"]["bytes"] == 29129356
    assert set(manifest["dependency_files"]) == {"requirements.txt", "requirements-win7-x86.txt", "package.json", "package-lock.json"}
    assert all(len(value) == 64 for value in manifest["dependency_files"].values())


def test_win7_harness_never_terminates_by_image_name():
    source = (ROOT / "tools/accept_win7.ps1").read_text()
    assert "taskkill /PID" in source
    assert "taskkill /f /im" not in source.lower()
    assert "ExecutablePath -eq $LocalExe" in source
    assert "GetActiveTcpListeners" in source
    assert "Hash-File $Exe" in source
    assert "$Home =" not in source
