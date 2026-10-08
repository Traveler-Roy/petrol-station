"""Verify a registered delivery artifact against its source snapshot, not the dirty worktree.

Schema v1 manifests register a single-file EXE (PyInstaller onefile, Win7 x86).
Schema v2 manifests register a zip package (PyInstaller onedir folder + launcher EXE, Win7 x86).
Schema v3 manifests register a zip package (PyInstaller onedir folder + launcher EXE, Windows x64).
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import re
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]

CUSTOMER_FILE_SUFFIXES = (".xls", ".xlsx", ".mp4", ".mov", ".db")

# schema_version -> 期望的包内二进制架构
ARCHITECTURES = {
    2: {"machine": 0x014C, "magic": 0x010B, "pe_check": "pe32_i386", "python_dll": "python38.dll"},
    3: {"machine": 0x8664, "magic": 0x020B, "pe_check": "pe32plus_x64", "python_dll": "python312.dll"},
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def git_file(commit, path):
    return subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=ROOT)


def pe_machine(data: bytes) -> int | None:
    """Return the PE Machine value, or None when the buffer is not a valid PE."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if offset + 24 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        return None
    return struct.unpack_from("<H", data, offset + 4)[0]


def pe_machine_magic(data: bytes) -> tuple[int, int] | None:
    """Return (machine, optional_header_magic) for a PE image, or None when invalid."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if offset + 24 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        return None
    machine = struct.unpack_from("<H", data, offset + 4)[0]
    optional_size = struct.unpack_from("<H", data, offset + 20)[0]
    if optional_size < 2 or offset + 24 + optional_size > len(data):
        return None
    return machine, struct.unpack_from("<H", data, offset + 24)[0]


def check_source_identity(manifest, check):
    """Checks shared by v1/v2/v3: dependency hashes and the registered build identity.

    BUILD_ID 绑定分两个时期：旧机制要求快照内 build_info.py 的字面量等于清单
    build_id；新机制（构建入口按线注入 PETROL_BUILD_ID）要求清单声明 line 且
    build_id 带该线前缀，内嵌标识的最终确认以客体验收的 BUILD_ID 行为准。
    """
    commit = manifest["source_snapshot_commit"]
    source = git_file(commit, "src/petrol_station_app/build_info.py")
    if b"PETROL_BUILD_ID" in source:
        line = manifest.get("line")
        if line:
            check("registered_line_matches_build_id", manifest["build_id"].startswith(line + "-"))
    else:
        tree = ast.parse(source)
        build_ids = [ast.literal_eval(node.value) for node in tree.body
                     if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "BUILD_ID"
                                                            for target in node.targets)]
        check("registered_source_build_id", build_ids == [manifest["build_id"]])
    for path, expected in manifest["dependency_files"].items():
        check(f"dependency:{path}", sha256(git_file(commit, path)) == expected)


def check_static_files(manifest, read_bundled, check, static):
    """Compare each registered static file against the registered git snapshot.

    read_bundled(relative_posix_path) returns the bundled bytes or None.
    """
    commit = manifest["source_snapshot_commit"]
    for filename in manifest["static_files"]:
        rel = f"petrol_station_app/static/{filename}"
        stored = read_bundled(rel)
        expected = git_file(commit, "src/" + rel)
        check(f"static:{filename}", stored == expected)
        static[filename] = sha256(stored) if stored is not None else None


def find_bundled(package_files: dict[str, Path], rel: str) -> Path | None:
    """Locate a bundled file in an onedir package tree (flat 5.x or _internal/ 6.x layout)."""
    wanted = rel.lower()
    for name, path in package_files.items():
        normalized = name.replace("\\", "/").lower()
        if normalized == wanted or normalized.endswith("/" + wanted):
            return path
    return None


def verify_package(manifest, package=None):
    """Verify a schema v2/v3 zip package: archive identity, launcher EXE and bundled contents."""
    checks = []
    static = {}
    version = manifest.get("schema_version", 2)
    arch = ARCHITECTURES[version]

    def check(name, okay):
        checks.append({"name": name, "passed": bool(okay)})

    artifact = manifest["artifact"]
    archive_path = Path(package or ROOT / artifact["path"])
    data = archive_path.read_bytes()
    check("zip_sha256", sha256(data) == artifact["sha256"])
    check("zip_bytes", len(data) == artifact["bytes"])

    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.infolist():
                parts = Path(member.filename).parts
                if Path(member.filename).is_absolute() or ".." in parts:
                    raise RuntimeError(f"压缩包内存在非法路径：{member.filename}")
            archive.extractall(tmp)
        package_root = Path(tmp) / artifact["package_root"]
        check("package_root", package_root.is_dir())
        package_files = {
            path.relative_to(package_root).as_posix(): path
            for path in package_root.rglob("*") if path.is_file()
        } if package_root.is_dir() else {}

        exe_path = package_root / artifact["exe_name"]
        exe_data = exe_path.read_bytes() if exe_path.is_file() else b""
        check("exe_sha256", sha256(exe_data) == artifact["exe_sha256"])
        check(arch["pe_check"], pe_machine_magic(exe_data) == (arch["machine"], arch["magic"]))

        lowered = {name.lower() for name in package_files}
        python_dll = artifact.get("python_dll", arch["python_dll"]).lower()
        check("python_dll_present", any(
            name == python_dll or name.endswith("/" + python_dll) for name in lowered))
        for name in artifact.get("runtime_dlls", []):
            match = find_bundled(package_files, name)
            check(f"runtime_dll_present:{name}", match is not None)
            if match is not None:
                check(f"runtime_dll_arch:{name}", pe_machine(match.read_bytes()) == arch["machine"])

        check_static_files(manifest, lambda rel: _read_optional(find_bundled(package_files, rel)), check, static)
        source_file = find_bundled(package_files, "petrol_station_app/static/_source_commit")
        if source_file is not None or manifest.get("bundled_source_commit"):
            identities = ("petrol_station_app/static/_source_commit", "petrol_station_app/static/_build_id")
            check("source_identity_files_unique", all(sum(
                name.replace("\\", "/").lower() == identity or name.replace("\\", "/").lower().endswith("/" + identity)
                for name in package_files) == 1 for identity in identities))
            source = manifest["source_snapshot_commit"]
            valid_commit = bool(re.fullmatch(r"[0-9a-f]{40}", source))
            check("registered_full_source_commit", valid_commit)
            check("bundled_source_commit_matches", source_file is not None and source_file.read_text(encoding="utf-8").strip() == source)
            line = manifest.get("line")
            check("source_identity_matches_package_architecture", line == ("win-x64" if manifest["schema_version"] == 3 else "win7-x86"))
            check("build_id_binds_full_source_commit", valid_commit and line in ("win-x64", "win7-x86") and
                  bool(re.fullmatch(re.escape(line) + r"-\d{8}-" + re.escape(source[:7]), manifest["build_id"])))
            build_file = find_bundled(package_files, "petrol_station_app/static/_build_id")
            check("source_identity_has_bundled_build_id", build_file is not None and
                  build_file.read_text(encoding="utf-8").strip() == manifest["build_id"])
        check("no_customer_workbooks_or_media", not any(
            name.lower().endswith(CUSTOMER_FILE_SUFFIXES) for name in package_files))
        check_source_identity(manifest, check)

    installer = manifest.get("installer")
    installer_digest = None
    if installer is not None:
        installer_path = ROOT / installer["path"]
        installer_data = installer_path.read_bytes() if installer_path.is_file() else b""
        installer_digest = sha256(installer_data)
        check("installer_sha256", installer_digest == installer["sha256"])
        check("installer_bytes", len(installer_data) == installer["bytes"])

    runtime = manifest.get("runtime_identity")
    if runtime is not None:
        check("runtime_identity_matches_build_id", runtime.get("build_id") == manifest["build_id"])
        evidence_path = runtime.get("evidence")
        evidence = None
        if evidence_path:
            candidate = Path(evidence_path)
            full_path = candidate if candidate.is_absolute() else ROOT / candidate
            if full_path.is_file():
                try:
                    evidence = json.loads(full_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    evidence = None
        check("runtime_evidence_present", evidence is not None)
        if evidence is not None:
            check("runtime_evidence_build_id", evidence.get("build_id") == manifest["build_id"])
            evidence_response = evidence.get("response") or {}
            check("runtime_evidence_response_build_id", evidence_response.get("build_id") == manifest["build_id"])
            evidence_zip = evidence.get("zip") or {}
            check("runtime_evidence_zip_sha256", evidence_zip.get("sha256") == artifact["sha256"])
            check("runtime_evidence_exe_sha256", evidence.get("exe_sha256") == artifact.get("exe_sha256"))
            check("runtime_evidence_checked_at", isinstance(evidence.get("checked_at"), str) and bool(evidence["checked_at"].strip()))

    if manifest.get("bundled_build_id"):
        bundled_id = None
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.namelist():
                normalized = member.replace("\\", "/")
                if normalized.endswith("petrol_station_app/static/_build_id"):
                    bundled_id = archive.read(member).decode("utf-8", "replace").strip()
                    break
        check("bundled_build_id_matches", bundled_id == manifest["build_id"])

    result = {"schema_version": version, "checked_at": datetime.now(timezone.utc).isoformat(),
              "status": "pass" if all(item["passed"] for item in checks) else "fail",
              "build_id": manifest["build_id"], "source_snapshot_commit": manifest["source_snapshot_commit"],
              "zip_sha256": sha256(data), "exe_sha256": sha256(exe_data),
              "checks": checks, "static_sha256": static,
              "scope": "Artifact identity and archived static assets only; not runtime/guest acceptance"}
    if installer is not None:
        result["installer_sha256"] = installer_digest
    if runtime is not None:
        result["runtime_build_id"] = runtime.get("build_id")
    return result


def _read_optional(path: Path | None):
    return path.read_bytes() if path is not None else None


def verify_onefile(manifest, exe=None):
    """Verify a schema v1 single-file EXE through its embedded PyInstaller archive."""
    from PyInstaller.archive.readers import CArchiveReader

    artifact = manifest["artifact"]
    artifact_path = Path(exe or ROOT / artifact["path"])
    data = artifact_path.read_bytes()
    checks = []
    static = {}

    def check(name, okay):
        checks.append({"name": name, "passed": bool(okay)})

    check("exe_sha256", sha256(data) == artifact["sha256"])
    check("exe_size", len(data) == artifact["bytes"])
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    check("pe32_i386", data[:2] == b"MZ" and data[offset:offset + 4] == b"PE\0\0"
          and struct.unpack_from("<H", data, offset + 4)[0] == 0x014C
          and struct.unpack_from("<H", data, offset + 24)[0] == 0x010B)
    check_source_identity(manifest, check)

    archive = CArchiveReader(str(artifact_path))
    names = {name.replace("\\", "/"): name for name in archive.toc}
    check("python38_dll", "python38.dll" in names)

    def read_bundled(rel):
        return archive.extract(names[rel]) if rel in names else None

    check_static_files(manifest, read_bundled, check, static)
    check("no_customer_workbooks_or_media", not any(name.lower().endswith(CUSTOMER_FILE_SUFFIXES)
                                                    for name in names))
    return {"schema_version": 1, "checked_at": datetime.now(timezone.utc).isoformat(),
            "status": "pass" if all(item["passed"] for item in checks) else "fail",
            "build_id": manifest["build_id"], "source_snapshot_commit": manifest["source_snapshot_commit"],
            "exe_sha256": sha256(data), "checks": checks, "static_sha256": static,
            "scope": "Artifact identity and archived static assets only; not runtime/Win7 acceptance"}


def verify(manifest_path, exe=None, package=None):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if manifest.get("schema_version", 1) >= 2:
        return verify_package(manifest, package)
    return verify_onefile(manifest, exe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="Explicit registered source/artifact manifest; historical manifests are retained.")
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(args.manifest, exe=args.exe, package=args.package)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
