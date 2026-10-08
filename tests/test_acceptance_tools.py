"""Acceptance tooling must report gaps, not turn them into passing evidence."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import pytest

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
    assert rows[1][5] == "输入缺失"
    assert rows[1][6] == 123.45
    assert rows[1][7:9] == [None, None]
    assert "未算通过" in rows[1][9]
    # Source blanks remain missing; a recorded zero is still a numeric fact.
    assert audit.source_number(None) is None
    assert audit.source_number("") is None
    assert audit.source_number(0) == "0"


def test_registered_artifact_has_full_source_and_dependency_identity():
    manifest = json.loads(
        (ROOT / "docs/releases/win-x64-20260929-0ed650f-current-test4.json").read_text()
    )
    assert manifest["line"] == "win-x64"
    assert len(manifest["source_snapshot_commit"]) == 40
    assert manifest["artifact"]["bytes"] == 41009800
    assert len(manifest["artifact"]["sha256"]) == 64
    assert len(manifest["artifact"]["exe_sha256"]) == 64
    assert set(manifest["dependency_files"]) == {"requirements.txt", "package.json", "package-lock.json"}
    assert all(len(value) == 64 for value in manifest["dependency_files"].values())
    assert manifest["installer"]["bytes"] == 31657556
    assert len(manifest["installer"]["sha256"]) == 64
    assert manifest["runtime_identity"]["build_id"] == manifest["build_id"]
    assert manifest["bundled_build_id"] is True


def _minimal_pe32() -> bytes:
    import struct

    pe_offset = 0x40
    optional_size = 0x00E0
    number_sections = 1
    section_table_end = pe_offset + 24 + optional_size + number_sections * 40
    image = bytearray(max(0x40, section_table_end))
    image[:2] = b"MZ"
    image[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<H", image, pe_offset + 4, 0x014C)
    struct.pack_into("<H", image, pe_offset + 6, number_sections)
    struct.pack_into("<H", image, pe_offset + 20, optional_size)
    struct.pack_into("<H", image, pe_offset + 24, 0x010B)
    struct.pack_into("<I", image, 0x3C, pe_offset)
    return bytes(image)


def _build_fake_package(root, extras=()):
    import zipfile

    app = root / "PetrolStationApp-Win7-x86"
    (app / "petrol_station_app" / "static").mkdir(parents=True)
    (app / "PetrolStationApp-Win7-x86.exe").write_bytes(_minimal_pe32())
    (app / "python38.dll").write_bytes(b"python")
    (app / "vcruntime140.dll").write_bytes(_minimal_pe32())
    (app / "petrol_station_app" / "static" / "index.html").write_text("<html/>", encoding="utf-8")
    for relative, payload in extras:
        target = app / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    archive = root / "PetrolStationApp-Win7-x86.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for path in sorted(app.rglob("*")):
            if path.is_file():
                handle.write(path, path.relative_to(root).as_posix())
    return archive


def _write_v2_manifest(tmp_path, archive, tool, monkeypatch):
    import hashlib
    import json
    import zipfile

    payload = archive.read_bytes()
    with zipfile.ZipFile(archive) as handle:
        exe_bytes = handle.read("PetrolStationApp-Win7-x86/PetrolStationApp-Win7-x86.exe")
    manifest = {
        "schema_version": 2,
        "build_id": "test-build",
        "source_snapshot_commit": "a" * 40,
        "business_source_commit": "b" * 40,
        "artifact": {
            "path": "deliverable/PetrolStationApp-Win7-x86.zip",
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "package_root": "PetrolStationApp-Win7-x86",
            "exe_name": "PetrolStationApp-Win7-x86.exe",
            "exe_sha256": hashlib.sha256(exe_bytes).hexdigest(),
            "runtime_dlls": ["vcruntime140.dll"],
        },
        "dependency_files": {},
        "static_files": ["index.html"],
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    def fake_git_file(_commit, rel):
        if rel == "src/petrol_station_app/build_info.py":
            return b'BUILD_ID = "test-build"\n'
        if rel == "src/petrol_station_app/static/index.html":
            return b"<html/>"
        raise AssertionError(f"unexpected git file: {rel}")

    monkeypatch.setattr(tool, "git_file", fake_git_file)
    return path


def test_verify_release_v2_accepts_matching_zip_package(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_package(tmp_path / "out")
    manifest_path = _write_v2_manifest(tmp_path, archive, tool, monkeypatch)

    result = tool.verify(manifest_path, package=archive)

    assert result["schema_version"] == 2
    assert result["status"] == "pass"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == []


def test_verify_release_v2_rejects_customer_workbook_inside_package(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_package(
        tmp_path / "out",
        extras=[("runtime/uploads/orders.xlsx", b"PK\x03\x04")],
    )
    manifest_path = _write_v2_manifest(tmp_path, archive, tool, monkeypatch)

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["no_customer_workbooks_or_media"]


def _minimal_pe64() -> bytes:
    import struct

    pe_offset = 0x40
    optional_size = 0x00F0
    number_sections = 1
    section_table_end = pe_offset + 24 + optional_size + number_sections * 40
    image = bytearray(max(0x40, section_table_end))
    image[:2] = b"MZ"
    image[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<H", image, pe_offset + 4, 0x8664)
    struct.pack_into("<H", image, pe_offset + 6, number_sections)
    struct.pack_into("<H", image, pe_offset + 20, optional_size)
    struct.pack_into("<H", image, pe_offset + 24, 0x020B)
    struct.pack_into("<I", image, 0x3C, pe_offset)
    return bytes(image)


def _build_fake_x64_package(root, exe_bytes=None, bundled_build_id=None, bundled_source_commit=None):
    import zipfile

    app = root / "PetrolStationApp"
    (app / "petrol_station_app" / "static").mkdir(parents=True)
    (app / "PetrolStationApp.exe").write_bytes(exe_bytes if exe_bytes is not None else _minimal_pe64())
    (app / "_internal").mkdir()
    (app / "_internal" / "python312.dll").write_bytes(b"python")
    (app / "sqlite3.dll").write_bytes(_minimal_pe64())
    (app / "petrol_station_app" / "static" / "index.html").write_text("<html/>", encoding="utf-8")
    if bundled_build_id is not None:
        (app / "petrol_station_app" / "static" / "_build_id").write_text(
            bundled_build_id + "\n", encoding="utf-8"
        )
    if bundled_source_commit is not None:
        (app / "petrol_station_app" / "static" / "_source_commit").write_text(
            bundled_source_commit + "\n", encoding="utf-8"
        )
    archive = root / "PetrolStationApp.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for path in sorted(app.rglob("*")):
            if path.is_file():
                handle.write(path, path.relative_to(root).as_posix())
    return archive


@pytest.mark.parametrize("bundled_commit,registered_commit,line,build_id,expected_failed", [
    ("a" * 40, "a" * 40, "win-x64", "win-x64-20261008-aaaaaaa", []),
    ("b" * 40, "a" * 40, "win-x64", "win-x64-20261008-aaaaaaa", ["bundled_source_commit_matches"]),
    (None, "a" * 40, "win-x64", "win-x64-20261008-aaaaaaa", ["source_identity_files_unique", "bundled_source_commit_matches"]),
    ("aaaaaaa", "aaaaaaa", "win-x64", "win-x64-20261008-aaaaaaa", ["registered_full_source_commit", "build_id_binds_full_source_commit"]),
    ("a" * 40, "a" * 40, "win-x64", "win-x64-20261008-bbbbbbb", ["build_id_binds_full_source_commit"]),
    ("a" * 40, "a" * 40, "win7-x86", "win7-x86-20261008-aaaaaaa", ["source_identity_matches_package_architecture"]),
])
def test_release_full_source_identity_matches_package_and_architecture(tmp_path, monkeypatch, bundled_commit, registered_commit, line, build_id, expected_failed):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out", bundled_build_id=build_id, bundled_source_commit=bundled_commit)
    path = _write_v3_manifest_line_injection(tmp_path, archive, tool, monkeypatch, build_id)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.update(source_snapshot_commit=registered_commit, bundled_source_commit=True, bundled_build_id=True, line=line)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = tool.verify(path, package=archive)
    assert result["status"] == ("fail" if expected_failed else "pass")
    assert [check["name"] for check in result["checks"] if not check["passed"]] == expected_failed


def test_release_rejects_multiple_frozen_source_identities(tmp_path, monkeypatch):
    import zipfile

    tool = load_tool("verify_release")
    build_id = "win-x64-20261008-aaaaaaa"
    archive = _build_fake_x64_package(tmp_path / "out", bundled_build_id=build_id, bundled_source_commit="a" * 40)
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr("PetrolStationApp/_internal/petrol_station_app/static/_source_commit", "a" * 40)
    path = _write_v3_manifest_line_injection(tmp_path, archive, tool, monkeypatch, build_id)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.update(line="win-x64", bundled_source_commit=True, bundled_build_id=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = tool.verify(path, package=archive)
    assert result["status"] == "fail"
    assert [check["name"] for check in result["checks"] if not check["passed"]] == ["source_identity_files_unique"]


def _write_v3_manifest(tmp_path, archive, tool, monkeypatch, installer=True):
    import hashlib
    import json
    import zipfile

    payload = archive.read_bytes()
    with zipfile.ZipFile(archive) as handle:
        exe_bytes = handle.read("PetrolStationApp/PetrolStationApp.exe")
    manifest = {
        "schema_version": 3,
        "build_id": "test-build-x64",
        "source_snapshot_commit": "a" * 40,
        "artifact": {
            "path": "deliverable/PetrolStationApp.zip",
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "package_root": "PetrolStationApp",
            "exe_name": "PetrolStationApp.exe",
            "exe_sha256": hashlib.sha256(exe_bytes).hexdigest(),
            "runtime_dlls": ["sqlite3.dll"],
        },
        "dependency_files": {},
        "static_files": ["index.html"],
    }
    if installer:
        installer_path = tmp_path / "PetrolStationApp-Setup-test.exe"
        installer_path.write_bytes(b"installer")
        manifest["installer"] = {
            "path": str(installer_path),
            "bytes": len(b"installer"),
            "sha256": hashlib.sha256(b"installer").hexdigest(),
        }
    path = tmp_path / "manifest-v3.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    def fake_git_file(_commit, rel):
        if rel == "src/petrol_station_app/build_info.py":
            return b'BUILD_ID = "test-build-x64"\n'
        if rel == "src/petrol_station_app/static/index.html":
            return b"<html/>"
        raise AssertionError(f"unexpected git file: {rel}")

    monkeypatch.setattr(tool, "git_file", fake_git_file)
    return path


def test_verify_release_v3_accepts_matching_x64_package(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest(tmp_path, archive, tool, monkeypatch)

    result = tool.verify(manifest_path, package=archive)

    assert result["schema_version"] == 3
    assert result["status"] == "pass"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == []


def test_verify_release_v3_rejects_i386_launcher(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out", exe_bytes=_minimal_pe32())
    manifest_path = _write_v3_manifest(tmp_path, archive, tool, monkeypatch)

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["pe32plus_x64"]


def test_verify_release_v3_rejects_missing_installer(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest(tmp_path, archive, tool, monkeypatch, installer=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["installer"] = {
        "path": str(tmp_path / "missing-setup.exe"),
        "bytes": 1,
        "sha256": "0" * 64,
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["installer_sha256", "installer_bytes"]


def test_win7_manifest_remains_registered_for_the_restored_line():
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
    assert "Copy-Item -LiteralPath $SourceDir -Destination $LocalAppDir -Recurse" in source
    assert "Split-Path -Parent $Exe" in source
    assert "$Home =" not in source


def test_current_win7_manifest_registers_the_head_build():
    manifest = json.loads((ROOT / "docs/releases/win7-x86-20260927-current.json").read_text())
    assert manifest["schema_version"] == 2
    assert manifest["line"] == "win7-x86"
    assert manifest["build_id"] == "win7-x86-20260927-09574cd"
    assert len(manifest["source_snapshot_commit"]) == 40
    assert manifest["artifact"]["bytes"] == 29543679
    assert len(manifest["artifact"]["sha256"]) == 64
    assert len(manifest["artifact"]["exe_sha256"]) == 64
    assert manifest["runtime_identity"]["build_id"] == manifest["build_id"]
    assert set(manifest["dependency_files"]) == {
        "requirements.txt",
        "requirements-win7-x86.txt",
        "package.json",
        "package-lock.json",
    }
    assert all(len(value) == 64 for value in manifest["dependency_files"].values())


def _write_v3_manifest_line_injection(tmp_path, archive, tool, monkeypatch, build_id):
    import hashlib
    import json
    import zipfile

    payload = archive.read_bytes()
    with zipfile.ZipFile(archive) as handle:
        exe_bytes = handle.read("PetrolStationApp/PetrolStationApp.exe")
    manifest = {
        "schema_version": 3,
        "line": "win7-x86",
        "build_id": build_id,
        "source_snapshot_commit": "a" * 40,
        "artifact": {
            "path": "deliverable/PetrolStationApp.zip",
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "package_root": "PetrolStationApp",
            "exe_name": "PetrolStationApp.exe",
            "exe_sha256": hashlib.sha256(exe_bytes).hexdigest(),
        },
        "dependency_files": {},
        "static_files": ["index.html"],
    }
    path = tmp_path / "manifest-line.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    def fake_git_file(_commit, rel):
        if rel == "src/petrol_station_app/build_info.py":
            return b'import os\nBUILD_ID = os.environ.get("PETROL_BUILD_ID", "dev-source-run")\n'
        if rel == "src/petrol_station_app/static/index.html":
            return b"<html/>"
        raise AssertionError(f"unexpected git file: {rel}")

    monkeypatch.setattr(tool, "git_file", fake_git_file)
    return path


def test_verify_release_line_injection_accepts_matching_line(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "pass"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == []


def test_verify_release_line_injection_rejects_wrong_line(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win-x64-20260927-abc1234"
    )

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["registered_line_matches_build_id"]


def _attach_runtime_identity(manifest_path, build_id, archive, tmp_path,
                             evidence_build_id=None, zip_sha256=None):
    import hashlib

    payload = archive.read_bytes()
    import zipfile
    with zipfile.ZipFile(archive) as handle:
        exe_bytes = handle.read("PetrolStationApp/PetrolStationApp.exe")
    evidence = {
        "checked_at": "2026-09-27T00:00:00+00:00",
        "external_petrol_build_id": None,
        "zip": {"path": "synthetic.zip", "sha256": zip_sha256 or hashlib.sha256(payload).hexdigest()},
        "exe_sha256": hashlib.sha256(exe_bytes).hexdigest(),
        "port": 18765,
        "endpoint": "http://127.0.0.1:18765/api/health",
        "response": {"status": "local-running", "build_id": evidence_build_id or build_id},
        "build_id": evidence_build_id or build_id,
        "expected_build_id": build_id,
        "matches_manifest": True,
    }
    evidence_path = tmp_path / "runtime-evidence.json"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["runtime_identity"] = {
        "build_id": build_id,
        "source": "/api/health",
        "checked_at": evidence["checked_at"],
        "evidence": str(evidence_path),
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_verify_release_runtime_identity_accepts_matching_build_id(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    _attach_runtime_identity(manifest_path, "win7-x86-20260927-abc1234", archive, tmp_path)

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "pass"
    assert result["runtime_build_id"] == "win7-x86-20260927-abc1234"


def test_verify_release_runtime_identity_rejects_mismatch(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    _attach_runtime_identity(
        manifest_path, "win7-x86-20260927-abc1234", archive, tmp_path, evidence_build_id="dev-source-run"
    )

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["runtime_evidence_build_id", "runtime_evidence_response_build_id"]


def test_verify_release_runtime_identity_requires_evidence_file(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    _attach_runtime_identity(manifest_path, "win7-x86-20260927-abc1234", archive, tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["runtime_identity"]["evidence"] = str(tmp_path / "missing-evidence.json")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["runtime_evidence_present"]


def test_verify_release_runtime_identity_rejects_zip_hash_mismatch(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    _attach_runtime_identity(
        manifest_path, "win7-x86-20260927-abc1234", archive, tmp_path, zip_sha256="f" * 64
    )

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["runtime_evidence_zip_sha256"]


def test_verify_release_bundled_build_id_accepts_matching_member(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(
        tmp_path / "out", bundled_build_id="win7-x86-20260927-abc1234"
    )
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["bundled_build_id"] = True
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "pass"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == []


def test_verify_release_bundled_build_id_rejects_mismatch(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(
        tmp_path / "out", bundled_build_id="dev-source-run"
    )
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["bundled_build_id"] = True
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["bundled_build_id_matches"]


def test_verify_release_bundled_build_id_requires_member(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["bundled_build_id"] = True
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["bundled_build_id_matches"]


def test_capture_tool_hashes_and_assembles_evidence(tmp_path, monkeypatch):
    import hashlib
    import zipfile

    capture = load_tool("capture_runtime_identity")

    exe = tmp_path / "app" / "PetrolStationApp.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"exe-bytes")
    zip_path = tmp_path / "out" / "PetrolStationApp.zip"
    zip_path.parent.mkdir(parents=True)
    with zipfile.ZipFile(zip_path, "w") as handle:
        handle.write(exe, "PetrolStationApp/PetrolStationApp.exe")

    class FakeProcess:
        pid = 4242

    monkeypatch.setattr(capture.subprocess, "Popen", lambda *a, **k: FakeProcess())
    monkeypatch.setattr(capture, "terminate_process", lambda p: None)
    monkeypatch.setattr(
        capture,
        "wait_for_health",
        lambda port, timeout: {"status": "local-running", "build_id": "win7-x86-20260927-abc1234"},
    )
    monkeypatch.delenv("PETROL_BUILD_ID", raising=False)

    evidence = capture.capture(
        exe, zip_path, "PetrolStationApp.exe", "win7-x86-20260927-abc1234", 18765, 5
    )

    assert evidence["zip"]["sha256"] == hashlib.sha256(zip_path.read_bytes()).hexdigest()
    assert evidence["exe_sha256"] == hashlib.sha256(b"exe-bytes").hexdigest()
    assert evidence["response"]["build_id"] == "win7-x86-20260927-abc1234"
    assert evidence["matches_manifest"] is True
    assert evidence["checked_at"]


def test_capture_tool_flags_mismatched_health_build_id(tmp_path, monkeypatch):
    import zipfile

    capture = load_tool("capture_runtime_identity")

    exe = tmp_path / "app" / "PetrolStationApp.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"exe-bytes")
    zip_path = tmp_path / "out" / "PetrolStationApp.zip"
    zip_path.parent.mkdir(parents=True)
    with zipfile.ZipFile(zip_path, "w") as handle:
        handle.write(exe, "PetrolStationApp/PetrolStationApp.exe")

    class FakeProcess:
        pid = 4242

    monkeypatch.setattr(capture.subprocess, "Popen", lambda *a, **k: FakeProcess())
    monkeypatch.setattr(capture, "terminate_process", lambda p: None)
    monkeypatch.setattr(
        capture, "wait_for_health", lambda port, timeout: {"build_id": "dev-source-run"}
    )
    monkeypatch.delenv("PETROL_BUILD_ID", raising=False)

    evidence = capture.capture(
        exe, zip_path, "PetrolStationApp.exe", "win7-x86-20260927-abc1234", 18765, 5
    )

    assert evidence["matches_manifest"] is False


def test_verify_release_runtime_identity_rejects_bad_exe_hash(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    _attach_runtime_identity(manifest_path, "win7-x86-20260927-abc1234", archive, tmp_path)
    evidence_path = tmp_path / "runtime-evidence.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["exe_sha256"] = "e" * 64
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["runtime_evidence_exe_sha256"]


def test_verify_release_runtime_identity_rejects_missing_checked_at(tmp_path, monkeypatch):
    tool = load_tool("verify_release")
    archive = _build_fake_x64_package(tmp_path / "out")
    manifest_path = _write_v3_manifest_line_injection(
        tmp_path, archive, tool, monkeypatch, "win7-x86-20260927-abc1234"
    )
    _attach_runtime_identity(manifest_path, "win7-x86-20260927-abc1234", archive, tmp_path)
    evidence_path = tmp_path / "runtime-evidence.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["checked_at"] = ""
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")

    result = tool.verify(manifest_path, package=archive)

    assert result["status"] == "fail"
    failed = [check["name"] for check in result["checks"] if not check["passed"]]
    assert failed == ["runtime_evidence_checked_at"]


def test_win7_acceptance_preserves_explicit_station_for_requests_and_downloads():
    source = (ROOT / "tools/accept_win7.ps1").read_text(encoding="utf-8-sig")
    assert source.count('$Request.Headers.Add("X-Station", $StationHeader)') == 2
    assert '$Web.Headers.Add("X-Station", $StationHeader)' in source
    assert "[Uri]::EscapeDataString" in source
    assert source.index("$StationHeader = [Uri]::EscapeDataString") < source.index("$null = Upload $Order")
