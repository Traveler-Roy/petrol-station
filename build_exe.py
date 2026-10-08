from __future__ import annotations

from pathlib import Path
from datetime import datetime
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
import tempfile

from tools.release_source import create_source_manifest, validated_source_commit, verify_source_manifest


ROOT = Path(__file__).resolve().parent
BUILD_ROOT = Path(os.environ.get("PETROL_BUILD_ROOT", "").strip() or ROOT / "build")
BUILD_DIR = BUILD_ROOT / "pyinstaller"
DELIVERY_README_SOURCE = ROOT / "docs" / "delivery" / "Windows使用说明.txt"
DELIVERY_README_FILENAME = "Windows使用说明.txt"
WINDOWS7_README_SOURCE = ROOT / "docs" / "delivery" / "Windows7使用说明.txt"
WINDOWS7_README_FILENAME = "Windows7使用说明.txt"


def delivery_dir() -> Path:
    """Delivery output directory; override with the PETROL_DELIVERY_DIR environment variable."""
    override = os.environ.get("PETROL_DELIVERY_DIR", "").strip()
    return Path(override) if override else ROOT / "deliverable"


DIST_DIR = delivery_dir()

# 逻辑组件 -> 候选 DLL 名（兼容 conda 与 python-build-standalone 两种运行时）
REQUIRED_DLLS = {
    "sqlite3": ["sqlite3.dll"],
    "ssl": ["libssl-3-x64.dll", "libssl-1_1-x64.dll", "libssl-3.dll", "libssl-1_1.dll"],
    "crypto": ["libcrypto-3-x64.dll", "libcrypto-1_1-x64.dll", "libcrypto-3.dll", "libcrypto-1_1.dll"],
    "ffi": ["ffi.dll", "libffi-8.dll", "ffi-8.dll", "libffi-7.dll", "ffi-7.dll"],
}
OPTIONAL_DLLS = {
    "lzma": ["liblzma.dll", "lzma.dll"],
    "bz2": ["libbz2.dll", "bz2.dll"],
    "expat": ["libexpat.dll", "libexpat-1.dll"],
    "zlib": ["zlib.dll", "zlib1.dll"],
}


def write_delivery_readme(deliverable_dir: Path = DIST_DIR) -> Path:
    """Write the tracked Windows instructions beside a delivery executable."""
    target = deliverable_dir / DELIVERY_README_FILENAME
    text = DELIVERY_README_SOURCE.read_text(encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8-sig")
    return target


def write_windows7_readme(deliverable_dir: Path = DIST_DIR) -> Path:
    """Write the tracked Windows 7 instructions beside a Win7 x86 delivery package."""
    target = deliverable_dir / WINDOWS7_README_FILENAME
    text = WINDOWS7_README_SOURCE.read_text(encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8-sig")
    return target


def _library_dirs() -> list[Path]:
    exe_dir = Path(sys.executable).resolve().parent
    candidates = [
        exe_dir / "Library" / "bin",          # conda 环境
        Path(sys.base_prefix) / "DLLs",        # python.org / uv venv
        Path(sys.base_prefix),                 # 少数发行版直接放根目录
    ]
    return [path for path in candidates if path.is_dir()]


def _pe_header(path: Path) -> tuple[bytes, int]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise RuntimeError(f"无法读取 PE 文件 {path}：{exc}") from exc

    if len(data) < 2:
        raise RuntimeError(f"PE 文件截断：{path}")
    if data[:2] != b"MZ":
        raise RuntimeError(f"无效 DOS/PE 文件（缺少 MZ 签名）：{path}")
    if len(data) < 0x40:
        raise RuntimeError(f"PE 文件截断（DOS 头不完整）：{path}")

    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset < 0x40:
        raise RuntimeError(f"无效 PE 文件（e_lfanew 指向 DOS 头内部）：{path}")
    if pe_offset > len(data) or len(data) - pe_offset < 24:
        raise RuntimeError(f"PE 文件截断（PE 头不完整）：{path}")
    if data[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise RuntimeError(f"无效 PE 文件（缺少 PE 签名）：{path}")
    return data, pe_offset


def pe_machine(path: Path) -> int:
    data, pe_offset = _pe_header(path)
    return struct.unpack_from("<H", data, pe_offset + 4)[0]


def runtime_binaries(expected_machine: int | None = None) -> list[Path]:
    library_dirs = _library_dirs()

    def find(names: list[str]) -> tuple[Path | None, list[str]]:
        rejected: list[str] = []
        for directory in library_dirs:
            for name in names:
                candidate = directory / name
                if candidate.exists():
                    if expected_machine is None:
                        return candidate, rejected
                    try:
                        actual_machine = pe_machine(candidate)
                    except RuntimeError as exc:
                        rejected.append(str(exc))
                        continue
                    if actual_machine != expected_machine:
                        rejected.append(
                            f"{candidate}（PE Machine 0x{actual_machine:04X}，"
                            f"要求 0x{expected_machine:04X}）"
                        )
                        continue
                    return candidate, rejected
        return None, rejected

    binaries: list[Path] = []
    missing: list[str] = []
    rejected: list[str] = []
    for component, names in REQUIRED_DLLS.items():
        found, component_rejected = find(names)
        if found is None:
            missing.append(f"{component}({'/'.join(names)})")
            rejected.extend(component_rejected)
        else:
            binaries.append(found)
    if missing:
        message = f"Native runtime DLLs missing: {', '.join(missing)}"
        if rejected:
            message += "；架构不匹配或无效的候选：" + "；".join(rejected)
        raise RuntimeError(message)
    for names in OPTIONAL_DLLS.values():
        found, _rejected = find(names)
        if found is not None:
            binaries.append(found)
    return binaries


def pyinstaller_command(
    *,
    name: str = "PetrolStationApp",
    dist_dir: Path = DIST_DIR,
    build_dir: Path = BUILD_DIR,
    extra_binaries: list[Path] | None = None,
    binary_machine: int | None = None,
) -> list[str]:
    import numpy  # noqa: PLC0415 - 按实际安装版本选择 hidden import 路径

    numpy_exceptions = "numpy._core._exceptions" if numpy.__version__.startswith("2.") else "numpy.core._exceptions"
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--noconsole",
        "--name", name,
        "--paths", str(ROOT / "src"),
        "--hidden-import", numpy_exceptions,
        # pydantic/fastapi 在 Python 3.8 下靠它解析 3.10 语法注解，运行时动态加载，必须显式打进包
        "--hidden-import", "eval_type_backport",
        # setuptools 75+ 的 pkg_resources 链（jaraco.context）依赖它，PyInstaller 运行钩子会触发导入
        "--hidden-import", "backports.tarfile",
        "--add-data", f"{ROOT / 'src' / 'petrol_station_app' / 'static'};petrol_station_app/static",
        "--distpath", str(dist_dir),
        "--workpath", str(build_dir),
        "--specpath", str(build_dir),
        str(ROOT / "desktop_launcher.py"),
    ]
    binaries = runtime_binaries(expected_machine=binary_machine)
    if extra_binaries:
        if binary_machine is not None:
            for binary in extra_binaries:
                actual_machine = pe_machine(binary)
                if actual_machine != binary_machine:
                    raise RuntimeError(
                        f"附加 DLL 架构不匹配：{binary} 的 PE Machine 为 "
                        f"0x{actual_machine:04X}，要求 0x{binary_machine:04X}"
                    )
        binaries.extend(extra_binaries)
    for binary in binaries:
        command.extend(["--add-binary", f"{binary};."])
    return command


def package_zip(app_dir: Path) -> Path:
    """Zip an onedir build folder into deliverable/<Name>.zip and return the archive path."""
    app_dir = app_dir.resolve()
    archive_path = app_dir.parent / f"{app_dir.name}.zip"
    if archive_path.exists():
        archive_path.unlink()
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(app_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(app_dir.parent).as_posix())
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    print(f"交付压缩包：{archive_path}")
    print(f"压缩包 SHA-256：{digest}")
    return archive_path


def build_frontend() -> None:
    """Bundle assets and verify content versions before packaging them.

    PETROL_SKIP_FRONTEND_BUILD=1 跳过打包器重建，只打包当前已入库的静态资源。
    跳过模式必须证明产物来自当前提交：frontend/、静态资源目录和构建脚本
    的工作树必须干净，否则拒绝构建，防止把陈旧产物登记成“当前 HEAD”。
    """
    if os.environ.get("PETROL_SKIP_FRONTEND_BUILD", "").strip() == "1":
        print("跳过前端重建（PETROL_SKIP_FRONTEND_BUILD=1），仅核验内容版本")
        require_committed_frontend_assets()
    else:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        subprocess.run([npm, "run", "build:frontend"], cwd=ROOT, check=True)
    node = "node.exe" if os.name == "nt" else "node"
    subprocess.run([node, "scripts/stamp-static-assets.mjs", "--check"], cwd=ROOT, check=True)


FRONTEND_ASSET_PATHS = (
    "frontend",
    "src/petrol_station_app/static",
    "scripts",
    "package.json",
    "package-lock.json",
)


def require_committed_frontend_assets() -> None:
    """Refuse to package pre-built assets while their sources have uncommitted changes.

    status --porcelain 在跨文件系统（如 Windows git 访问 WSL UNC）时可能因
    stat 缓存出现“幻影修改”；再以内容级 git diff HEAD 复核，内容一致即视为干净。
    """
    try:
        output = subprocess.run(
            ["git", "-C", str(ROOT), "status", "--porcelain", "--", *FRONTEND_ASSET_PATHS],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        # Windows Git cannot dereference a Linux worktree's .git pointer. A
        # Linux-generated full-commit/content proof is required in that case.
        try:
            validated_source_commit(ROOT)
            explicit = os.environ.get("PETROL_SOURCE_COMMIT", "").strip()
            if not explicit:
                raise RuntimeError("缺少完整 PETROL_SOURCE_COMMIT")
            verify_source_manifest(ROOT, os.environ.get("PETROL_SOURCE_MANIFEST") or ROOT / "build-source-manifest.json", explicit)
        except RuntimeError as proof_error:
            raise RuntimeError("PETROL_SKIP_FRONTEND_BUILD=1 需要 Git 或完整来源清单核验前端资源已入库：" + str(proof_error)) from exc
        return
    if not output.strip():
        return
    # status 依赖 stat 缓存，跨操作系统/文件系统（Windows git 访问 WSL UNC）会把
    # 内容一致的文件报成修改；--numstat/--name-status 强制内容比对，0/0 的 M 才是
    # 幻影修改，新增/删除/重命名/任何内容行变化都视为真实修改。
    name_status = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "HEAD", "--name-status", "--", *FRONTEND_ASSET_PATHS],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    numstat = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "HEAD", "--numstat", "--", *FRONTEND_ASSET_PATHS],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    counts = {}
    for line in numstat.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            counts[parts[2]] = parts[:2]
    real_changes = []
    for line in name_status.splitlines():
        parts = line.split("\t")
        status = parts[0]
        path = parts[-1]
        added, deleted = counts.get(path, ("-", "-"))
        if status != "M" or added != "0" or deleted != "0":
            real_changes.append(line)
    if real_changes:
        raise RuntimeError(
            "PETROL_SKIP_FRONTEND_BUILD=1 要求 frontend/、静态资源与构建脚本无未提交修改，"
            "请先完整构建并提交静态产物：\n" + output
        )
    print("警告：git status 报告前端资源有修改，但内容级 diff 与 HEAD 一致（跨文件系统 stat 差异），继续构建")


def build_line_id(prefix: str) -> str:
    """Bind BUILD_ID to a verified full source SHA; missing Git never becomes nogit."""
    if prefix not in {"win-x64", "win7-x86"}:
        raise RuntimeError("交付 BUILD_ID 的架构线无效：" + prefix)
    date = datetime.now().strftime("%Y%m%d")
    commit = validated_source_commit(ROOT)
    requested = os.environ.get("PETROL_BUILD_ID", "").strip()
    if requested:
        match = re.fullmatch(re.escape(prefix) + r"-(\d{8})-" + re.escape(commit[:7]), requested)
        if not match:
            raise RuntimeError("PETROL_BUILD_ID 必须与架构线及完整源码 SHA 对应。")
        datetime.strptime(match.group(1), "%Y%m%d")
        return requested
    return f"{prefix}-{date}-{commit[:7]}"


def require_committed_release_inputs() -> str:
    """Check all tracked contents after the frontend build, before packaging."""
    commit = validated_source_commit(ROOT)
    proof = os.environ.get("PETROL_SOURCE_MANIFEST", "").strip()
    if proof:
        verify_source_manifest(ROOT, proof, commit)
        return commit
    try:
        manifest, _archive = create_source_manifest(ROOT)
    except (OSError, subprocess.CalledProcessError):
        verify_source_manifest(ROOT, ROOT / "build-source-manifest.json", commit)
        return commit
    if manifest["source_snapshot_commit"] != commit:
        raise RuntimeError("来源提交在构建期间发生变化。")
    with tempfile.TemporaryDirectory() as temporary:
        import json
        target = Path(temporary) / "source.json"
        target.write_text(json.dumps(manifest), encoding="utf-8")
        verify_source_manifest(ROOT, target, commit)
    return commit


def write_source_commit_file(build_dir: Path, commit: str) -> Path:
    from tools.release_source import full_commit
    build_dir.mkdir(parents=True, exist_ok=True)
    target = build_dir / "_source_commit"
    target.write_text(full_commit(commit) + "\n", encoding="utf-8")
    return target


def write_build_id_file(build_dir: Path, build_id: str) -> Path:
    """把 BUILD_ID 写入构建工作目录，作为包内静态资源随包分发（固化运行时标识）。

    环境变量在构建期设置不会被 PyInstaller 固化；必须落成一个数据文件随包打入，
    运行时由 build_info 以包内资源方式读回。
    """
    build_dir.mkdir(parents=True, exist_ok=True)
    target = build_dir / "_build_id"
    target.write_text(build_id + "\n", encoding="utf-8")
    return target


def inject_build_id(prefix: str) -> str:
    """Inject the line-specific BUILD_ID for this build and all child processes."""
    build_id = build_line_id(prefix)
    os.environ["PETROL_BUILD_ID"] = build_id
    return build_id


def main() -> None:
    build_id = inject_build_id("win-x64")
    print(f"BUILD_ID={build_id}")
    build_frontend()
    source_commit = require_committed_release_inputs()
    app_dir = DIST_DIR / "PetrolStationApp"
    stale_zip = DIST_DIR / "PetrolStationApp.zip"
    # 只清理本构建自己的产物；PETROL_DELIVERY_DIR 可能是多产物共用的交付目录
    for directory in [app_dir, BUILD_DIR]:
        if directory.exists():
            shutil.rmtree(directory)
    if stale_zip.exists():
        stale_zip.unlink()
    command = pyinstaller_command(dist_dir=DIST_DIR, build_dir=BUILD_DIR)
    id_file = write_build_id_file(BUILD_DIR, build_id)
    source_file = write_source_commit_file(BUILD_DIR, source_commit)
    command.extend(["--add-data", f"{id_file};petrol_station_app/static"])
    command.extend(["--add-data", f"{source_file};petrol_station_app/static"])
    subprocess.run(command, check=True)
    if require_committed_release_inputs() != source_commit:
        raise RuntimeError("源码提交在打包期间变化，拒绝生成交付压缩包。")
    readme = write_delivery_readme(app_dir)
    archive = package_zip(app_dir)
    print(f"程序文件夹：{app_dir}")
    print(f"交付说明：{readme}")
    print(r"运行数据目录：桌面\PetrolStationApp（或 LOCALAPPDATA 回退，见使用说明）")


if __name__ == "__main__":
    main()
