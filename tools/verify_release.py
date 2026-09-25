"""Verify a registered delivery artifact against its source snapshot, not the dirty worktree.

Schema v1 manifests register a single-file EXE (PyInstaller onefile).
Schema v2 manifests register a zip package (PyInstaller onedir folder + launcher EXE).
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "docs/releases/win7-x86-20260905-audit-remediation1.json"

CUSTOMER_FILE_SUFFIXES = (".xls", ".xlsx", ".mp4", ".mov", ".db")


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


def is_pe32_i386(data: bytes) -> bool:
    machine = pe_machine(data)
    if machine != 0x014C:
        return False
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    return struct.unpack_from("<H", data, offset + 24)[0] == 0x010B


def check_source_identity(manifest, check):
    """Checks shared by v1/v2: registered build id and dependency file hashes."""
    commit = manifest["source_snapshot_commit"]
    source = ast.parse(git_file(commit, "src/petrol_station_app/build_info.py"))
    build_ids = [ast.literal_eval(node.value) for node in source.body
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
    """Verify a schema v2 zip package: archive identity, launcher EXE and bundled contents."""
    checks = []
    static = {}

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
        check("pe32_i386", is_pe32_i386(exe_data))

        lowered = {name.lower() for name in package_files}
        check("python38_dll", any(name.endswith("python38.dll") for name in lowered))
        for name in artifact.get("runtime_dlls", []):
            match = find_bundled(package_files, name)
            check(f"runtime_dll_present:{name}", match is not None)
            if match is not None:
                check(f"runtime_dll_i386:{name}", pe_machine(match.read_bytes()) == 0x014C)

        check_static_files(manifest, lambda rel: _read_optional(find_bundled(package_files, rel)), check, static)
        check("no_customer_workbooks_or_media", not any(
            name.lower().endswith(CUSTOMER_FILE_SUFFIXES) for name in package_files))
        check_source_identity(manifest, check)

    return {"schema_version": 2, "checked_at": datetime.now(timezone.utc).isoformat(),
            "status": "pass" if all(item["passed"] for item in checks) else "fail",
            "build_id": manifest["build_id"], "source_snapshot_commit": manifest["source_snapshot_commit"],
            "zip_sha256": sha256(data), "exe_sha256": sha256(exe_data),
            "checks": checks, "static_sha256": static,
            "scope": "Artifact identity and archived static assets only; not runtime/Win7 acceptance"}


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
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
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
