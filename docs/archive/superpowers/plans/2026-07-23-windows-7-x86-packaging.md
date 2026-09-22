# Windows 7 x86 通用版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 生成一个可在 Windows 7 SP1 32 位和 64 位系统运行的 `PetrolStationApp-Win7-x86.exe`，并保留可重复构建及验收资料。

**Architecture:** 当前业务代码保持不变，新增独立的 Win7 x86 依赖锁和构建入口。构建入口复用现有 PyInstaller 参数，但在执行前强制校验 Python 3.8、32 位进程及 PyInstaller 5.13.2，并收集 x86 原生运行库；构建后静态校验 PE 架构，再在 Win7 x86/x64 虚拟机进行功能验收。

**Tech Stack:** Python 3.8.10 x86、PyInstaller 5.13.2、FastAPI 0.115.6、uvicorn 0.32.1（纯 Python h11，不安装 `uvicorn[standard]`）、pandas 2.0.3、NumPy 1.24.4、pytest。

---

## 文件结构

- Create: `requirements-win7-x86.txt` — Win7/Python 3.8/x86 专用锁定依赖。
- Create: `build_win7_x86.py` — 环境校验、x86 运行库发现、PyInstaller 命令与输出校验。
- Create: `tools/build_win7_x86.ps1` — 在 Windows 中创建/复用 Python 3.8 x86 环境并执行测试和构建。
- Modify: `build_exe.py` — 将通用命令生成逻辑参数化，避免 Win7 构建覆盖当前 64 位 EXE。
- Modify: `tests/test_packaging.py` — 覆盖 Win7 环境拒绝条件、输出命名、运行库和 PE32 校验。
- Create: `tests/test_python38_compatibility.py` — 校验源码可被 Python 3.8 语法解析。
- Create: `deliverable/Windows7使用说明.txt` — 客户运行与故障日志说明。
- Create after build: `deliverable/PetrolStationApp-Win7-x86.exe` — 最终交付物。
- Create after VM test: `docs/Windows7兼容性测试记录-2026-07-23.md` — x86/x64 验收记录。

当前工作区的 `.git` 是空目录，不是有效 Git 仓库。因此以下任务完成后只能保留可验证的文件变更；若用户之后恢复 Git 元数据，再按任务边界补交 commit，不在本计划中擅自执行 `git init`。

### Task 1: 锁定 Python 3.8 x86 依赖

**Files:**
- Create: `requirements-win7-x86.txt`
- Test: `tests/test_packaging.py`

- [ ] **Step 1: 写依赖锁测试**

在 `tests/test_packaging.py` 增加：

```python
def test_win7_requirements_pin_legacy_runtime_without_native_uvicorn_extras():
    root = Path(__file__).resolve().parents[1]
    requirements = (root / "requirements-win7-x86.txt").read_text(encoding="utf-8")

    assert "pyinstaller==5.13.2" in requirements.lower()
    assert "pandas==2.0.3" in requirements.lower()
    assert "numpy==1.24.4" in requirements.lower()
    assert "pydantic==2.6.1" in requirements.lower()
    assert "pydantic-core==2.16.2" in requirements.lower()
    assert "uvicorn==0.32.1" in requirements.lower()
    assert "uvicorn[standard]" not in requirements.lower()
    assert "httptools" not in requirements.lower()
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```bash
pytest tests/test_packaging.py::test_win7_requirements_pin_legacy_runtime_without_native_uvicorn_extras -v
```

Expected: FAIL，原因是 `requirements-win7-x86.txt` 不存在。

- [ ] **Step 3: 创建 Win7 x86 依赖锁**

创建 `requirements-win7-x86.txt`：

```text
fastapi==0.115.6
starlette==0.41.3
pydantic==2.6.1
pydantic-core==2.16.2
annotated-types==0.7.0
eval-type-backport==0.2.2
typing-extensions==4.12.2
anyio==4.5.2
idna==3.10
sniffio==1.3.1
uvicorn==0.32.1
h11==0.14.0
click==8.1.8
colorama==0.4.6
pandas==2.0.3
numpy==1.24.4
python-dateutil==2.9.0.post0
pytz==2025.2
tzdata==2025.2
six==1.17.0
openpyxl==3.1.5
et-xmlfile==2.0.0
xlrd==2.0.1
python-multipart==0.0.20
pyinstaller==5.13.2
pyinstaller-hooks-contrib==2023.10
altgraph==0.17.4
pefile==2023.2.7
pywin32-ctypes==0.2.3
setuptools==69.5.1
```

不加入 pytest、httpx 等开发依赖；Windows 构建前的业务回归测试继续由当前开发环境执行。Win7 x86 环境只执行导入冒烟测试和打包，避免把测试工具打入依赖面。

- [ ] **Step 4: 运行测试并确认通过**

Run:

```bash
pytest tests/test_packaging.py::test_win7_requirements_pin_legacy_runtime_without_native_uvicorn_extras -v
```

Expected: PASS。

### Task 2: 参数化现有 PyInstaller 命令

**Files:**
- Modify: `build_exe.py`
- Modify: `tests/test_packaging.py`

- [ ] **Step 1: 写输出名称与目录不互相覆盖的测试**

在 `tests/test_packaging.py` 增加：

```python
def test_pyinstaller_command_accepts_a_distinct_name_and_build_dir(tmp_path):
    from build_exe import pyinstaller_command

    command = pyinstaller_command(
        name="PetrolStationApp-Win7-x86",
        dist_dir=tmp_path / "deliverable",
        build_dir=tmp_path / "build",
    )

    assert command[command.index("--name") + 1] == "PetrolStationApp-Win7-x86"
    assert command[command.index("--distpath") + 1] == str(tmp_path / "deliverable")
    assert command[command.index("--workpath") + 1] == str(tmp_path / "build")
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```bash
pytest tests/test_packaging.py::test_pyinstaller_command_accepts_a_distinct_name_and_build_dir -v
```

Expected: FAIL，`pyinstaller_command()` 尚不接受参数。

- [ ] **Step 3: 参数化命令生成函数**

把 `build_exe.py` 中的签名和固定参数改为：

```python
def pyinstaller_command(
    *,
    name: str = "PetrolStationApp",
    dist_dir: Path = DIST_DIR,
    build_dir: Path = BUILD_DIR,
    extra_binaries: list[Path] | None = None,
) -> list[str]:
    import numpy

    numpy_exceptions = (
        "numpy._core._exceptions"
        if numpy.__version__.startswith("2.")
        else "numpy.core._exceptions"
    )
    binaries = runtime_binaries()
    if extra_binaries:
        binaries.extend(extra_binaries)
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--noconsole",
        "--name", name,
        "--paths", str(ROOT / "src"),
        "--hidden-import", numpy_exceptions,
        "--hidden-import", "eval_type_backport",
        "--add-data", f"{ROOT / 'src' / 'petrol_station_app' / 'static'};petrol_station_app/static",
        "--distpath", str(dist_dir),
        "--workpath", str(build_dir),
        "--specpath", str(build_dir),
        str(ROOT / "desktop_launcher.py"),
    ]
    for binary in binaries:
        command.extend(["--add-binary", f"{binary};."])
    return command
```

保留现有默认值，使当前 `build_exe.py` 行为不变。

- [ ] **Step 4: 运行原有及新增打包单测**

Run:

```bash
pytest tests/test_packaging.py -v
```

Expected: 当前非 Windows 环境中依赖真实 Windows DLL 的既有用例可按现状失败或跳过；所有纯命令结构测试 PASS，且无新增失败。

### Task 3: 新增 Win7 x86 环境与 PE 校验

**Files:**
- Create: `build_win7_x86.py`
- Modify: `tests/test_packaging.py`

- [ ] **Step 1: 写环境校验、运行库发现和 PE 校验测试**

在 `tests/test_packaging.py` 增加：

```python
def test_win7_build_rejects_wrong_python_version(monkeypatch):
    import build_win7_x86

    monkeypatch.setattr(build_win7_x86.sys, "version_info", (3, 11, 0))
    monkeypatch.setattr(build_win7_x86.struct, "calcsize", lambda _: 4)

    with pytest.raises(RuntimeError, match="Python 3.8"):
        build_win7_x86.validate_build_environment()


def test_win7_build_rejects_64_bit_python(monkeypatch):
    import build_win7_x86

    monkeypatch.setattr(build_win7_x86.sys, "version_info", (3, 8, 10))
    monkeypatch.setattr(build_win7_x86.struct, "calcsize", lambda _: 8)

    with pytest.raises(RuntimeError, match="32 位"):
        build_win7_x86.validate_build_environment()


def test_pe_machine_type_accepts_i386_and_rejects_amd64(tmp_path):
    from build_win7_x86 import validate_pe32

    i386 = tmp_path / "i386.exe"
    i386.write_bytes(b"MZ" + b"\0" * 58 + (64).to_bytes(4, "little") + b"PE\0\0" + b"\x4c\x01")
    validate_pe32(i386)

    amd64 = tmp_path / "amd64.exe"
    amd64.write_bytes(b"MZ" + b"\0" * 58 + (64).to_bytes(4, "little") + b"PE\0\0" + b"\x64\x86")
    with pytest.raises(RuntimeError, match="x86"):
        validate_pe32(amd64)
```

并在文件顶部补充：

```python
import pytest
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```bash
pytest tests/test_packaging.py -k "win7_build or pe_machine_type" -v
```

Expected: FAIL，原因是 `build_win7_x86.py` 不存在。

- [ ] **Step 3: 实现 Win7 x86 构建入口**

创建 `build_win7_x86.py`，包含：

```python
from __future__ import annotations

import importlib.metadata
from pathlib import Path
import shutil
import struct
import subprocess
import sys

from build_exe import BUILD_DIR, DIST_DIR, pyinstaller_command


ROOT = Path(__file__).resolve().parent
NAME = "PetrolStationApp-Win7-x86"
WIN7_BUILD_DIR = BUILD_DIR.parent / "pyinstaller-win7-x86"
UCRT_NAMES = {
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
}


def validate_build_environment() -> None:
    if tuple(sys.version_info[:2]) != (3, 8):
        raise RuntimeError("Win7 兼容包必须使用 Python 3.8 构建。")
    if struct.calcsize("P") != 4:
        raise RuntimeError("Win7 通用包必须使用 32 位 Python 构建。")
    version = importlib.metadata.version("pyinstaller")
    if version != "5.13.2":
        raise RuntimeError(f"需要 PyInstaller 5.13.2，当前为 {version}。")


def _ucrt_candidates() -> list[Path]:
    candidates = []
    override = os.environ.get("UCRT_X86_DIR")
    if override:
        candidates.append(Path(override))
    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if program_files_x86:
        redist = Path(program_files_x86) / "Windows Kits" / "10" / "Redist"
        candidates.extend(sorted(redist.glob("*/ucrt/DLLs/x86"), reverse=True))
    return candidates


def app_local_runtime_binaries() -> list[Path]:
    runtime_dirs = [Path(sys.base_prefix), Path(sys.base_prefix) / "DLLs"]
    binaries = []
    for name in ("vcruntime140.dll", "vcruntime140_1.dll"):
        match = next((directory / name for directory in runtime_dirs if (directory / name).exists()), None)
        if match:
            binaries.append(match)
    ucrt_dir = next((directory for directory in _ucrt_candidates() if directory.is_dir()), None)
    if ucrt_dir is None:
        raise RuntimeError("未找到 x86 Universal CRT；请设置 UCRT_X86_DIR。")
    missing = sorted(name for name in UCRT_NAMES if not (ucrt_dir / name).exists())
    if missing:
        raise RuntimeError(f"x86 Universal CRT 不完整：{', '.join(missing)}")
    binaries.extend(ucrt_dir / name for name in sorted(UCRT_NAMES))
    return binaries


def validate_pe32(path: Path) -> None:
    data = path.read_bytes()
    if data[:2] != b"MZ" or len(data) < 66:
        raise RuntimeError("输出文件不是有效 PE。")
    pe_offset = int.from_bytes(data[60:64], "little")
    if data[pe_offset:pe_offset + 4] != b"PE\0\0":
        raise RuntimeError("输出文件缺少 PE 签名。")
    machine = int.from_bytes(data[pe_offset + 4:pe_offset + 6], "little")
    if machine != 0x014C:
        raise RuntimeError(f"输出文件不是 x86 PE32，Machine=0x{machine:04X}。")


def main() -> None:
    validate_build_environment()
    if WIN7_BUILD_DIR.exists():
        shutil.rmtree(WIN7_BUILD_DIR)
    executable = DIST_DIR / f"{NAME}.exe"
    if executable.exists():
        executable.unlink()
    command = pyinstaller_command(
        name=NAME,
        dist_dir=DIST_DIR,
        build_dir=WIN7_BUILD_DIR,
        extra_binaries=app_local_runtime_binaries(),
    )
    subprocess.run(command, check=True)
    validate_pe32(executable)
    print(f"交付文件：{executable}")


if __name__ == "__main__":
    main()
```

同时补上缺少的：

```python
import os
```

实现时对运行库列表以实际 Windows SDK x86 Redist 内容复核；测试要求是缺失时明确终止，不能静默生成半兼容 EXE。

- [ ] **Step 4: 运行新增单测**

Run:

```bash
pytest tests/test_packaging.py -k "win7_build or pe_machine_type" -v
```

Expected: PASS。

### Task 4: 校验 Python 3.8 源码兼容

**Files:**
- Create: `tests/test_python38_compatibility.py`

- [ ] **Step 1: 写 Python 3.8 语法解析测试**

创建：

```python
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_runtime_python_files_parse_as_python38():
    paths = [
        ROOT / "desktop_launcher.py",
        ROOT / "run_server.py",
        *sorted((ROOT / "src").rglob("*.py")),
    ]
    failures = []
    for path in paths:
        source = path.read_text(encoding="utf-8")
        try:
            ast.parse(source, filename=str(path), feature_version=(3, 8))
        except SyntaxError as exc:
            failures.append(f"{path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
    assert failures == []
```

- [ ] **Step 2: 运行测试**

Run:

```bash
pytest tests/test_python38_compatibility.py -v
```

Expected: PASS；若失败，只修改报告中不受 Python 3.8 支持的语法，不做无关重构。

- [ ] **Step 3: 在实际 Python 3.8 x86 环境执行导入冒烟测试**

Run on Windows:

```powershell
.\.win7-x86\Scripts\python.exe -c "import struct; assert struct.calcsize('P') == 4; import pandas, numpy, fastapi, uvicorn; from petrol_station_app.app import app; print(pandas.__version__, numpy.__version__, len(app.routes))"
```

Expected: 输出 `2.0.3 1.24.4` 和大于 0 的路由数量，进程退出码为 0。

### Task 5: 提供可重复执行的 Windows 构建脚本

**Files:**
- Create: `tools/build_win7_x86.ps1`
- Modify: `tests/test_packaging.py`

- [ ] **Step 1: 写脚本内容测试**

在 `tests/test_packaging.py` 增加：

```python
def test_win7_powershell_builder_uses_x86_python_and_locked_requirements():
    root = Path(__file__).resolve().parents[1]
    script = (root / "tools" / "build_win7_x86.ps1").read_text(encoding="utf-8")

    assert "requirements-win7-x86.txt" in script
    assert "build_win7_x86.py" in script
    assert "struct.calcsize('P')" in script
    assert ".win7-x86" in script
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```bash
pytest tests/test_packaging.py::test_win7_powershell_builder_uses_x86_python_and_locked_requirements -v
```

Expected: FAIL，脚本不存在。

- [ ] **Step 3: 创建 PowerShell 构建脚本**

创建 `tools/build_win7_x86.ps1`：

```powershell
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = $env:PYTHON38_X86
if (-not $Python) {
    $Python = "C:\Python38-32\python.exe"
}
if (-not (Test-Path $Python)) {
    throw "未找到 Python 3.8 x86。请将 PYTHON38_X86 指向 python.exe。"
}

$Venv = Join-Path $Root ".win7-x86"
if (-not (Test-Path $Venv)) {
    & $Python -m venv $Venv
}
$VenvPython = Join-Path $Venv "Scripts\python.exe"
& $VenvPython -c "import sys, struct; assert sys.version_info[:2] == (3, 8); assert struct.calcsize('P') == 4"
& $VenvPython -m pip install --upgrade "pip==24.0"
& $VenvPython -m pip install -r (Join-Path $Root "requirements-win7-x86.txt")
$env:PYTHONPATH = Join-Path $Root "src"
& $VenvPython -c "import pandas, numpy, fastapi, uvicorn; from petrol_station_app.app import app; assert pandas.__version__ == '2.0.3'; assert numpy.__version__ == '1.24.4'; assert app.routes"
& $VenvPython (Join-Path $Root "build_win7_x86.py")
```

- [ ] **Step 4: 运行脚本内容测试**

Run:

```bash
pytest tests/test_packaging.py::test_win7_powershell_builder_uses_x86_python_and_locked_requirements -v
```

Expected: PASS。

### Task 6: 编写客户说明并完成开发环境回归

**Files:**
- Create: `deliverable/Windows7使用说明.txt`
- Modify: `tests/test_packaging.py`

- [ ] **Step 1: 写交付说明测试**

在 `tests/test_packaging.py` 增加：

```python
def test_windows7_readme_names_supported_systems_and_log_path():
    root = Path(__file__).resolve().parents[1]
    text = (root / "deliverable" / "Windows7使用说明.txt").read_text(encoding="utf-8")

    assert "Windows 7 SP1 32 位" in text
    assert "Windows 7 SP1 64 位" in text
    assert "runtime\\desktop.log" in text
    assert "无需安装 Python" in text
```

- [ ] **Step 2: 运行测试并确认失败**

Run:

```bash
pytest tests/test_packaging.py::test_windows7_readme_names_supported_systems_and_log_path -v
```

Expected: FAIL，说明文件不存在。

- [ ] **Step 3: 创建客户说明**

创建 `deliverable/Windows7使用说明.txt`，写明：

```text
加油站表单智能整理系统（Windows 7 通用版）

支持：Windows 7 SP1 32 位、Windows 7 SP1 64 位。
双击 PetrolStationApp-Win7-x86.exe 即可运行，无需安装 Python。
程序只在本机 127.0.0.1 启动服务，请勿开放到局域网或互联网。
数据默认保存在桌面 PetrolStationApp 文件夹，请定期备份该文件夹。
如双击后未打开页面，请查看：
桌面\PetrolStationApp\runtime\desktop.log
并将日志文件发给维护人员。
```

- [ ] **Step 4: 运行开发环境完整回归**

Run:

```bash
pytest -q
```

Expected: 不新增失败；记录项目原有的环境相关 packaging 失败，不把既有失败误报为本次回归。

### Task 7: 在 Windows 构建并静态验证最终 EXE

**Files:**
- Create: `deliverable/PetrolStationApp-Win7-x86.exe`

- [ ] **Step 1: 准备 Python 3.8.10 x86 与 Windows SDK x86 UCRT**

安装 Python 3.8.10 32 位，设置：

```powershell
$env:PYTHON38_X86 = "C:\Python38-32\python.exe"
$RedistRoot = "C:\Program Files (x86)\Windows Kits\10\Redist"
$Ucrt = Get-ChildItem $RedistRoot -Directory |
    Sort-Object Name -Descending |
    ForEach-Object { Join-Path $_.FullName "ucrt\DLLs\x86" } |
    Where-Object { Test-Path $_ } |
    Select-Object -First 1
if (-not $Ucrt) { throw "Windows SDK 中未找到 x86 UCRT Redist。" }
$env:UCRT_X86_DIR = $Ucrt
```

Expected: 两个路径都存在；`& $env:PYTHON38_X86 -c "import struct; print(struct.calcsize('P'))"` 输出 `4`。

- [ ] **Step 2: 执行构建**

Run:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build_win7_x86.ps1
```

Expected: 生成 `deliverable\PetrolStationApp-Win7-x86.exe`，构建脚本打印交付路径。

- [ ] **Step 3: 校验 PE 类型与内嵌版本**

Run from WSL or a machine with binutils:

```bash
file deliverable/PetrolStationApp-Win7-x86.exe
objdump -p deliverable/PetrolStationApp-Win7-x86.exe | sed -n '1,80p'
```

Expected:

```text
PE32 executable (GUI) Intel 80386, for MS Windows
```

不得出现 `PE32+` 或 `x86-64`。

- [ ] **Step 4: 在当前 Windows 主机执行冒烟测试**

双击 EXE，确认浏览器打开，访问 `/api/health` 返回 200；导入一份 `tests/fixtures/order_details.xlsx` 并导出报表。

### Task 8: Win7 x86/x64 虚拟机验收

**Files:**
- Create: `docs/Windows7兼容性测试记录-2026-07-23.md`

- [ ] **Step 1: 建立干净 Win7 SP1 x86 快照**

推荐使用免费的 VMware Workstation Pro；创建 2 核、2 GB 内存、30 GB 磁盘的 Win7 SP1 x86 虚拟机，不安装 Python，不额外安装 VC Runtime，关闭网络后建立“干净系统”快照。

- [ ] **Step 2: 执行 Win7 SP1 x86 验收**

逐项记录：

```text
启动
xls 导入
xlsx 导入
数据保存
报表导出
重启后数据保留
中文路径
普通用户权限
离线运行
端口占用回退
EXE 所在目录只读
```

Expected: 全部 PASS；失败时保存 `runtime\desktop.log`。

- [ ] **Step 3: 建立并验收 Win7 SP1 x64**

创建 2 核、4 GB 内存、40 GB 磁盘的 Win7 SP1 x64 虚拟机，同样不预装 Python/VC Runtime，重复 Step 2，确认任务管理器中程序以 32 位进程运行。

- [ ] **Step 4: 写测试记录**

创建 `docs/Windows7兼容性测试记录-2026-07-23.md`，包含：

```markdown
# Windows 7 兼容性测试记录

| 环境 | 系统版本 | 架构 | 是否干净系统 | 结果 |
| --- | --- | --- | --- | --- |
| VM-1 | Windows 7 SP1 | x86 | 是 | PASS/FAIL |
| VM-2 | Windows 7 SP1 | x64 | 是 | PASS/FAIL |

## 功能明细

记录启动、导入、保存、导出、重启、中文路径、普通权限、离线、端口回退和只读目录结果。

## 失败与日志

若无失败，写“无”；若有失败，记录复现步骤和 `desktop.log` 摘要。
```

- [ ] **Step 5: Win10/11 x64 冒烟测试**

在当前主机执行启动、xlsx 导入和报表导出。Expected: PASS。

## 计划自审结果

- 规格覆盖：单 EXE、x86 架构、Python 3.8、锁定依赖、app-local 运行库、日志、Win7 x86/x64 与现代 Windows 冒烟测试均有对应任务。
- 占位符检查：无；Windows SDK 版本目录由 PowerShell 和 Python 构建入口自动发现。
- 类型一致性：`pyinstaller_command(..., extra_binaries=list[Path])`、`app_local_runtime_binaries() -> list[Path]` 和测试调用一致。
- 范围：只修改打包与交付资料，不改业务功能。
