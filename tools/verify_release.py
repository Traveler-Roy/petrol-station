"""Verify an immutable EXE against its registered source, not the dirty worktree."""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "docs/releases/win7-x86-20260905-audit-remediation1.json"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def git_file(commit, path):
    return subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=ROOT)


def verify(manifest_path, exe=None):
    from PyInstaller.archive.readers import CArchiveReader

    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    artifact = Path(exe or ROOT / manifest["artifact"]["path"])
    data = artifact.read_bytes()
    checks = []

    def check(name, okay):
        checks.append({"name": name, "passed": bool(okay)})

    check("exe_sha256", sha256(data) == manifest["artifact"]["sha256"])
    check("exe_size", len(data) == manifest["artifact"]["bytes"])
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    check("pe32_i386", data[:2] == b"MZ" and data[offset:offset + 4] == b"PE\0\0"
          and struct.unpack_from("<H", data, offset + 4)[0] == 0x014C
          and struct.unpack_from("<H", data, offset + 24)[0] == 0x010B)
    commit = manifest["source_snapshot_commit"]
    source = ast.parse(git_file(commit, "src/petrol_station_app/build_info.py"))
    build_ids = [ast.literal_eval(node.value) for node in source.body
                 if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "BUILD_ID"
                                                        for target in node.targets)]
    check("registered_source_build_id", build_ids == [manifest["build_id"]])
    for path, expected in manifest["dependency_files"].items():
        check(f"dependency:{path}", sha256(git_file(commit, path)) == expected)

    archive = CArchiveReader(str(artifact))
    names = {name.replace("\\", "/"): name for name in archive.toc}
    check("python38_dll", "python38.dll" in names)
    static = {}
    for filename in manifest["static_files"]:
        path = f"petrol_station_app/static/{filename}"
        stored = archive.extract(names[path]) if path in names else None
        expected = git_file(commit, "src/" + path)
        check(f"static:{filename}", stored == expected)
        static[filename] = sha256(stored) if stored is not None else None
    check("no_customer_workbooks_or_media", not any(name.lower().endswith((".xls", ".xlsx", ".mp4", ".mov", ".db"))
                                                    for name in names))
    return {"schema_version": 1, "checked_at": datetime.now(timezone.utc).isoformat(),
            "status": "pass" if all(item["passed"] for item in checks) else "fail",
            "build_id": manifest["build_id"], "source_snapshot_commit": commit,
            "exe_sha256": sha256(data), "checks": checks, "static_sha256": static,
            "scope": "Artifact identity and archived static assets only; not runtime/Win7 acceptance"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(args.manifest, args.exe)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
