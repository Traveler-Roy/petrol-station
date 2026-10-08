from __future__ import annotations

import importlib.metadata
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

from build_exe import (
    DIST_DIR,
    ROOT,
    BUILD_ROOT,
    build_frontend,
    inject_build_id,
    require_committed_release_inputs,
    package_zip,
    pe_machine,
    pyinstaller_command,
    write_build_id_file,
    write_source_commit_file,
    write_windows7_readme,
)


NAME = "PetrolStationApp-Win7-x86"
WIN7_BUILD_DIR = BUILD_ROOT / "pyinstaller-win7-x86"
PYINSTALLER_VERSION = "5.13.2"

UCRT_NAMES = [
    "ucrtbase.dll",
    "api-ms-win-crt-conio-l1-1-0.dll",
    "api-ms-win-crt-convert-l1-1-0.dll",
    "api-ms-win-crt-environment-l1-1-0.dll",
    "api-ms-win-crt-filesystem-l1-1-0.dll",
    "api-ms-win-crt-heap-l1-1-0.dll",
    "api-ms-win-crt-locale-l1-1-0.dll",
    "api-ms-win-crt-math-l1-1-0.dll",
    "api-ms-win-crt-multibyte-l1-1-0.dll",
    "api-ms-win-crt-private-l1-1-0.dll",
    "api-ms-win-crt-process-l1-1-0.dll",
    "api-ms-win-crt-runtime-l1-1-0.dll",
    "api-ms-win-crt-stdio-l1-1-0.dll",
    "api-ms-win-crt-string-l1-1-0.dll",
    "api-ms-win-crt-time-l1-1-0.dll",
    "api-ms-win-crt-utility-l1-1-0.dll",
]


def validate_build_environment() -> None:
    if sys.version_info[:2] != (3, 8):
        current = ".".join(str(part) for part in sys.version_info[:2])
        raise RuntimeError(f"Win7 x86 构建必须使用 Python 3.8，当前为 Python {current}")
    if struct.calcsize("P") != 4:
        raise RuntimeError("Win7 x86 构建必须使用 32 位 Python")
    try:
        current_pyinstaller = importlib.metadata.version("pyinstaller")
    except importlib.metadata.PackageNotFoundError as exc:
        raise RuntimeError(
            f"Win7 x86 构建必须安装 PyInstaller {PYINSTALLER_VERSION}，当前未安装"
        ) from exc
    if current_pyinstaller != PYINSTALLER_VERSION:
        raise RuntimeError(
            "PyInstaller 版本不匹配："
            f"当前 {current_pyinstaller}，要求 {PYINSTALLER_VERSION}"
        )


def _version_key(path: Path) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in path.parents[2].name.split("."))
    except ValueError:
        return ()


def _ucrt_candidates() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("UCRT_X86_DIR")
    if override:
        candidates.append(Path(override))

    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if program_files_x86:
        pattern_root = Path(program_files_x86) / "Windows Kits" / "10" / "Redist"
        discovered = list(pattern_root.glob("*/ucrt/DLLs/x86"))
        candidates.extend(sorted(discovered, key=_version_key, reverse=True))
    return candidates


def _find_i386(
    directories: list[Path],
    name: str,
) -> tuple[Path | None, list[str]]:
    rejected: list[str] = []
    for directory in directories:
        candidate = directory / name
        if candidate.is_file():
            try:
                machine = pe_machine(candidate)
            except RuntimeError as exc:
                rejected.append(str(exc))
                continue
            if machine != 0x014C:
                rejected.append(
                    f"{candidate}（PE Machine 0x{machine:04X}，要求 0x014C）"
                )
                continue
            return candidate, rejected
    return None, rejected


def app_local_runtime_binaries() -> list[Path]:
    python_root = Path(sys.base_prefix)
    python_dirs = [python_root, python_root / "DLLs"]
    required_vc, rejected_vc = _find_i386(python_dirs, "vcruntime140.dll")
    if required_vc is None:
        searched = ", ".join(str(path / "vcruntime140.dll") for path in python_dirs)
        message = f"缺少必需的 i386 vcruntime140.dll；已检查：{searched}"
        if rejected_vc:
            message += "；架构不匹配或无效的候选：" + "；".join(rejected_vc)
        raise RuntimeError(message)

    binaries = [required_vc]
    optional_vc, _rejected_optional_vc = _find_i386(
        python_dirs,
        "vcruntime140_1.dll",
    )
    if optional_vc is not None:
        binaries.append(optional_vc)

    ucrt_dir = None
    unusable: list[str] = []
    override = os.environ.get("UCRT_X86_DIR")
    if override:
        override_path = Path(override)
        if not override_path.exists():
            unusable.append(f"UCRT_X86_DIR={override_path} 不存在")
        elif not override_path.is_dir():
            unusable.append(f"UCRT_X86_DIR={override_path} 不是目录")

    for candidate in _ucrt_candidates():
        if not candidate.is_dir():
            continue
        missing = [name for name in UCRT_NAMES if not (candidate / name).is_file()]
        if missing:
            unusable.append(f"{candidate} 缺少文件：{', '.join(missing)}")
            continue

        rejected_ucrt: list[str] = []
        for name in UCRT_NAMES:
            path = candidate / name
            try:
                machine = pe_machine(path)
            except RuntimeError as exc:
                rejected_ucrt.append(str(exc))
                continue
            if machine != 0x014C:
                rejected_ucrt.append(
                    f"{path}（PE Machine 0x{machine:04X}，要求 0x014C）"
                )
        if rejected_ucrt:
            unusable.append(
                f"{candidate} 包含架构不匹配或无效的 DLL："
                + "；".join(rejected_ucrt)
            )
            continue

        ucrt_dir = candidate
        break

    if ucrt_dir is None:
        message = (
            "找不到完整的 x86 UCRT 目录；请设置 UCRT_X86_DIR，"
            "或安装 Windows 10 SDK x86 UCRT redist"
        )
        if unusable:
            message += "；已拒绝：" + "；".join(unusable)
        raise RuntimeError(message)
    binaries.extend(ucrt_dir / name for name in UCRT_NAMES)
    return binaries


def validate_pe32(path: Path) -> None:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise RuntimeError(f"无法读取 PE 文件 {path}：{exc}") from exc

    machine = pe_machine(path)
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if machine != 0x014C:
        raise RuntimeError(
            f"PE Machine 为 0x{machine:04X}，要求 i386 0x014C：{path}"
        )
    number_sections = struct.unpack_from("<H", data, pe_offset + 6)[0]
    if number_sections < 1:
        raise RuntimeError(f"无效 PE 文件（Section 数量必须至少为 1）：{path}")
    optional_size = struct.unpack_from("<H", data, pe_offset + 20)[0]
    if optional_size < 96:
        raise RuntimeError(
            f"无效 PE 文件（PE32 Optional Header 长度 {optional_size}，"
            f"至少需要 96）：{path}"
        )
    optional_offset = pe_offset + 24
    if optional_size > len(data) - optional_offset:
        raise RuntimeError(f"PE 文件截断（Optional Header 不完整）：{path}")
    optional_magic = struct.unpack_from("<H", data, optional_offset)[0]
    if optional_magic != 0x010B:
        raise RuntimeError(
            f"PE Optional Header Magic 为 0x{optional_magic:04X}，"
            f"要求 PE32 0x010B：{path}"
        )
    section_table_end = optional_offset + optional_size + number_sections * 40
    if section_table_end > len(data):
        raise RuntimeError(f"PE 文件截断（Section Table 不完整）：{path}")


def main() -> None:
    validate_build_environment()
    build_id = inject_build_id("win7-x86")
    print(f"BUILD_ID={build_id}")
    build_frontend()
    source_commit = require_committed_release_inputs()
    app_dir = DIST_DIR / NAME
    target = app_dir / f"{NAME}.exe"
    if WIN7_BUILD_DIR.exists():
        shutil.rmtree(WIN7_BUILD_DIR)
    if app_dir.exists():
        shutil.rmtree(app_dir)
    stale_zip = DIST_DIR / f"{NAME}.zip"
    if stale_zip.exists():
        stale_zip.unlink()

    id_file = write_build_id_file(WIN7_BUILD_DIR, build_id)
    source_file = write_source_commit_file(WIN7_BUILD_DIR, source_commit)
    command = pyinstaller_command(
        name=NAME,
        dist_dir=DIST_DIR,
        build_dir=WIN7_BUILD_DIR,
        extra_binaries=app_local_runtime_binaries(),
        binary_machine=0x014C,
    )
    command.extend(["--add-data", f"{id_file};petrol_station_app/static"])
    command.extend(["--add-data", f"{source_file};petrol_station_app/static"])
    subprocess.run(command, check=True)
    if require_committed_release_inputs() != source_commit:
        raise RuntimeError("源码提交在打包期间变化，拒绝生成交付压缩包。")
    validate_pe32(target)
    readme = write_windows7_readme(app_dir)
    archive = package_zip(app_dir)
    print(f"程序文件夹：{app_dir}")
    print(f"交付压缩包：{archive}")
    print(f"交付说明：{readme}")


if __name__ == "__main__":
    main()
