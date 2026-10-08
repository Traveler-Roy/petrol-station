"""Verify committed release inputs, including a Linux-to-Windows export proof."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile

COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
MANIFEST_NAME = "build-source-manifest.json"
PRODUCTION_DIRS = ("src", "frontend", "scripts", "tools", "installer")


def full_commit(value):
    if not isinstance(value, str) or not COMMIT_PATTERN.fullmatch(value):
        raise RuntimeError("交付源码标识必须是完整的40位小写 Git SHA，不能使用短 SHA 或 nogit。")
    return value


def safe_relative_path(value):
    if not isinstance(value, str):
        raise RuntimeError("来源清单文件路径必须是文本。")
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise RuntimeError("来源清单含非法文件路径：" + value)
    return path


def verify_source_manifest(root, manifest_path, expected_commit):
    root = Path(root).resolve()
    expected_commit = full_commit(expected_commit)
    try:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError("无法读取交付源码来源清单。请在 Linux Git 工作树生成清单后再构建。") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or full_commit(manifest.get("source_snapshot_commit")) != expected_commit:
        raise RuntimeError("来源清单的完整源码 SHA 与 PETROL_SOURCE_COMMIT 不一致。")
    files = manifest.get("files")
    if not isinstance(files, dict) or not {"build_exe.py", "src/petrol_station_app/static/app.js"}.issubset(files):
        raise RuntimeError("来源清单缺少必要构建输入。")
    for relative, digest in files.items():
        path = root / safe_relative_path(relative)
        if root not in path.resolve().parents or not isinstance(digest, str) or not HASH_PATTERN.fullmatch(digest):
            raise RuntimeError("来源清单的路径或哈希无效：" + relative)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("源码或已提交静态资源与来源清单不一致：" + relative)
    # Unregistered files can otherwise be picked up by imports or add-data.
    # Bytecode caches are produced by compilation and never source inputs.
    for directory in PRODUCTION_DIRS:
        for path in (root / directory).rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                continue
            if path.relative_to(root).as_posix() not in files:
                raise RuntimeError("构建输入存在未登记文件：" + path.relative_to(root).as_posix())
    return expected_commit


def validated_source_commit(root):
    """Use Git when readable; require a full-SHA file proof when Git cannot read UNC."""
    root = Path(root)
    explicit = os.environ.get("PETROL_SOURCE_COMMIT", "").strip()
    if explicit:
        full_commit(explicit)
    manifest_path = os.environ.get("PETROL_SOURCE_MANIFEST", "").strip()
    try:
        commit = full_commit(subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            text=True, stderr=subprocess.PIPE).strip())
    except (OSError, subprocess.CalledProcessError):
        if not explicit:
            raise RuntimeError("Git 不可用，交付构建必须提供完整 PETROL_SOURCE_COMMIT 和已验证来源清单，禁止 nogit 交付。")
        return verify_source_manifest(root, manifest_path or root / MANIFEST_NAME, explicit)
    if explicit and explicit != commit:
        raise RuntimeError("PETROL_SOURCE_COMMIT 与当前 Git HEAD 不一致，拒绝交付构建。")
    if manifest_path:
        verify_source_manifest(root, manifest_path, commit)
    return commit


def create_source_manifest(root):
    root = Path(root)
    commit = full_commit(subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"], text=True).strip())
    archive_data = subprocess.check_output(["git", "-C", str(root), "archive", "--format=zip", commit])
    files = {}
    with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            relative = safe_relative_path(member.filename).as_posix()
            data = archive.read(member)
            if not (root / relative).is_file() or (root / relative).read_bytes() != data:
                raise RuntimeError("来源工作树有未提交内容，不能登记为 Git 快照：" + relative)
            files[relative] = hashlib.sha256(data).hexdigest()
    manifest = {"schema_version": 1, "source_snapshot_commit": commit, "files": files}
    return manifest, archive_data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--export-dir", type=Path)
    args = parser.parse_args()
    if not args.output and not args.export_dir:
        parser.error("choose --output or --export-dir")
    manifest, archive_data = create_source_manifest(args.root)
    if args.export_dir:
        if args.export_dir.exists() and any(args.export_dir.iterdir()):
            raise RuntimeError("导出源码目录必须为空，不能覆盖已有源码或成品。")
        args.export_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
            archive.extractall(args.export_dir)
        target = args.export_dir / MANIFEST_NAME
    else:
        target = args.output
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify_source_manifest(args.export_dir or args.root, target, manifest["source_snapshot_commit"])
    print("PETROL_SOURCE_COMMIT=" + manifest["source_snapshot_commit"])
    print("PETROL_SOURCE_MANIFEST=" + str(target.resolve()))


if __name__ == "__main__":
    main()
