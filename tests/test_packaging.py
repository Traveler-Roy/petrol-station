import os
from pathlib import Path
import struct
import subprocess
import sys

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
import pytest


def test_delivery_readme_is_generated_with_current_scope_and_log_path(tmp_path):
    from build_exe import DELIVERY_README_SOURCE, write_delivery_readme

    path = write_delivery_readme(tmp_path)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    text = path.read_text(encoding="utf-8-sig")
    assert text == DELIVERY_README_SOURCE.read_text(encoding="utf-8")
    lines = {
        line.strip()
        for line in text.splitlines()
        if line.strip()
    }

    required_lines = {
        "Windows版使用说明",
        "本程序面向 Windows 10 和 Windows 11（64 位），通过安装程序部署。",
        "安装步骤需要管理员权限；日常使用无需管理员权限，也无需安装 Python。",
        "程序目录（默认 C:\\Program Files\\PetrolStationApp）无需可写；数据目录必须可写。",
        "先运行交付的 PetrolStationApp-Setup-<版本>.exe，按向导完成安装。",
        "安装后从开始菜单或桌面快捷方式启动；首次启动会等待浏览器自动打开，请不要连续重复点击。",
        "新版会识别占用默认端口的旧后台，并自动后移到可用端口。",
        r"默认数据目录是 桌面\PetrolStationApp。",
        r"标准 Desktop 目录不存在或不是文件夹时，数据目录回退为 %LOCALAPPDATA%\PetrolStationApp；如果 LOCALAPPDATA 也不可用，最终回退为 %USERPROFILE%\AppData\Local\PetrolStationApp。",
        "请备份实际使用的数据目录。",
        "删除班报会使与该班报关联的旧报表失效；必须重新上传班报，或明确跳过班报，然后重新生成报表。",
        r"未打开页面时，请查看实际数据目录下的 runtime\desktop.log，并将该日志文件发给维护人员。",
        "程序端口会自动回退，无需您修改端口设置。",
        "关闭浏览器页面不等于退出后台程序。",
        "如需完全退出，请打开任务管理器，结束所有 PetrolStationApp.exe 进程。",
        "如果曾连续或重复启动，任务管理器中可能有多个同名进程，请全部结束。",
        "通过系统“应用和功能”（或“安装的应用”）卸载本程序；卸载只移除程序目录，数据目录（默认 桌面\\PetrolStationApp）会保留。",
        "本程序仅供本机离线使用，访问地址为 127.0.0.1。不要开放到局域网或互联网。",
        "本说明面向 Windows 10 / Windows 11（64 位），不承诺未经验证的 Windows 7 或 Windows 8 支持。",
    }

    assert required_lines <= lines
    assert "win7-x86-20260905-audit-remediation1" not in text
    assert "PetrolStationApp-Win7-x86" not in text
    assert "KB3063858" not in text


def test_build_main_writes_readme_and_zips_app_folder_after_pyinstaller(monkeypatch, tmp_path):
    import build_exe

    dist_dir = tmp_path / "deliverable"
    build_dir = tmp_path / "build"
    calls = []
    monkeypatch.setattr(build_exe, "build_frontend", lambda: calls.append(("frontend",)))
    monkeypatch.setattr(build_exe, "inject_build_id", lambda prefix: f"{prefix}-test")
    monkeypatch.setattr(build_exe, "write_build_id_file", lambda d, b: Path("/tmp/_build_id"))
    monkeypatch.setattr(build_exe, "DIST_DIR", dist_dir)
    monkeypatch.setattr(build_exe, "BUILD_DIR", build_dir)
    monkeypatch.setattr(build_exe, "require_committed_release_inputs", lambda: "a" * 40)
    monkeypatch.setattr(build_exe, "write_source_commit_file", lambda d, c: Path("/tmp/_source_commit"))
    monkeypatch.setattr(build_exe, "pyinstaller_command", lambda **kwargs: ["pyinstaller"] if kwargs == {"dist_dir": dist_dir, "build_dir": build_dir} else pytest.fail("wrong isolated output"))
    monkeypatch.setattr(
        build_exe.subprocess,
        "run",
        lambda command, check: calls.append(("run", command, check)),
    )
    monkeypatch.setattr(
        build_exe,
        "write_delivery_readme",
        lambda directory: calls.append(("readme", directory)),
    )
    monkeypatch.setattr(
        build_exe,
        "package_zip",
        lambda app_dir: calls.append(("zip", app_dir)),
    )

    build_exe.main()

    app_dir = dist_dir / "PetrolStationApp"
    assert calls == [("frontend",), ("run", ["pyinstaller", "--add-data", "/tmp/_build_id;petrol_station_app/static", "--add-data", "/tmp/_source_commit;petrol_station_app/static"], True), ("readme", app_dir), ("zip", app_dir)]


def test_build_frontend_rebuilds_and_checks_static_versions(monkeypatch):
    import build_exe

    calls = []
    monkeypatch.setattr(build_exe.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    build_exe.build_frontend()

    assert calls == [
        (["npm.cmd" if build_exe.os.name == "nt" else "npm", "run", "build:frontend"], {"cwd": build_exe.ROOT, "check": True}),
        (["node.exe" if build_exe.os.name == "nt" else "node", "scripts/stamp-static-assets.mjs", "--check"], {"cwd": build_exe.ROOT, "check": True}),
    ]


def test_build_main_cleans_only_its_own_artifacts(monkeypatch, tmp_path):
    import build_exe

    dist_dir = tmp_path / "delivery"
    build_dir = tmp_path / "build"
    app_dir = dist_dir / "PetrolStationApp"
    app_dir.mkdir(parents=True)
    (app_dir / "old.txt").write_text("old", encoding="utf-8")
    stale_zip = dist_dir / "PetrolStationApp.zip"
    stale_zip.write_bytes(b"old zip")
    other_zip = dist_dir / "PetrolStationApp-Legacy.zip"
    other_zip.write_bytes(b"keep me")
    other_file = dist_dir / "notes.txt"
    other_file.write_text("keep me", encoding="utf-8")
    calls = []
    monkeypatch.setattr(build_exe, "build_frontend", lambda: calls.append(("frontend",)))
    monkeypatch.setattr(build_exe, "inject_build_id", lambda prefix: f"{prefix}-test")
    monkeypatch.setattr(build_exe, "write_build_id_file", lambda d, b: Path("/tmp/_build_id"))
    monkeypatch.setattr(build_exe, "DIST_DIR", dist_dir)
    monkeypatch.setattr(build_exe, "BUILD_DIR", build_dir)
    monkeypatch.setattr(build_exe, "require_committed_release_inputs", lambda: "a" * 40)
    monkeypatch.setattr(build_exe, "write_source_commit_file", lambda d, c: Path("/tmp/_source_commit"))
    monkeypatch.setattr(build_exe, "pyinstaller_command", lambda **kwargs: ["pyinstaller"])
    monkeypatch.setattr(
        build_exe.subprocess,
        "run",
        lambda command, check: calls.append(("run", command, check)),
    )
    monkeypatch.setattr(
        build_exe,
        "write_delivery_readme",
        lambda directory: calls.append(("readme", directory)),
    )
    monkeypatch.setattr(
        build_exe,
        "package_zip",
        lambda directory: calls.append(("zip", directory)),
    )

    build_exe.main()

    assert calls == [("frontend",), ("run", ["pyinstaller", "--add-data", "/tmp/_build_id;petrol_station_app/static", "--add-data", "/tmp/_source_commit;petrol_station_app/static"], True), ("readme", app_dir), ("zip", app_dir)]
    assert not app_dir.exists()
    assert not stale_zip.exists()
    assert other_zip.read_bytes() == b"keep me"
    assert other_file.read_text(encoding="utf-8") == "keep me"


def test_package_zip_archives_whole_folder_under_its_root_name(tmp_path):
    from build_exe import package_zip

    app_dir = tmp_path / "deliverable" / "PetrolStationApp-Win7-x86"
    (app_dir / "petrol_station_app" / "static").mkdir(parents=True)
    (app_dir / "PetrolStationApp-Win7-x86.exe").write_bytes(b"exe")
    (app_dir / "vcruntime140.dll").write_bytes(b"dll")
    (app_dir / "petrol_station_app" / "static" / "index.html").write_text("<html/>", encoding="utf-8")

    archive = package_zip(app_dir)

    assert archive == tmp_path / "deliverable" / "PetrolStationApp-Win7-x86.zip"
    import zipfile

    with zipfile.ZipFile(archive) as handle:
        names = set(handle.namelist())
    assert names == {
        "PetrolStationApp-Win7-x86/PetrolStationApp-Win7-x86.exe",
        "PetrolStationApp-Win7-x86/vcruntime140.dll",
        "PetrolStationApp-Win7-x86/petrol_station_app/static/index.html",
    }


def test_pyinstaller_command_builds_onedir_package(monkeypatch):
    import build_exe

    monkeypatch.setattr(build_exe, "runtime_binaries", lambda expected_machine=None: [])
    command = build_exe.pyinstaller_command()

    assert "--onefile" not in command
    assert "--noconsole" in command


def test_delivery_dir_defaults_to_project_deliverable(monkeypatch):
    import build_exe

    monkeypatch.delenv("PETROL_DELIVERY_DIR", raising=False)
    assert build_exe.delivery_dir() == build_exe.ROOT / "deliverable"


def test_delivery_dir_honors_environment_override(monkeypatch, tmp_path):
    import build_exe

    override = tmp_path / "Desktop" / "petrol-delivery"
    monkeypatch.setenv("PETROL_DELIVERY_DIR", str(override))
    assert build_exe.delivery_dir() == override


def test_packaged_paths_keep_runtime_data_outside_the_bundle(monkeypatch, tmp_path):
    from petrol_station_app.paths import application_root, bundled_resource_dir

    install_dir = tmp_path / "delivery"
    bundle_dir = tmp_path / "_MEI12345"
    monkeypatch.setenv("PETROL_STATION_HOME", str(install_dir))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)

    assert application_root() == install_dir
    assert bundled_resource_dir("static") == bundle_dir / "petrol_station_app" / "static"


def test_frozen_app_defaults_to_writable_local_app_data(monkeypatch, tmp_path):
    from petrol_station_app.paths import application_root

    monkeypatch.delenv("PETROL_STATION_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr("petrol_station_app.paths.Path.home", lambda: fake_home)

    # 桌面存在时优先放桌面，客户容易找到
    assert application_root() == fake_home / "Desktop" / "PetrolStationApp"

    # 桌面不存在时回退 LOCALAPPDATA
    (fake_home / "Desktop").rmdir()
    assert application_root() == tmp_path / "LocalAppData" / "PetrolStationApp"


def test_build_collects_conda_native_runtime_dlls():
    if sys.platform != "win32":
        pytest.skip("需要本机真实 Windows 运行时 DLL；合成 PE 测试仍跨平台执行")

    from build_exe import runtime_binaries

    names = {path.name.lower() for path in runtime_binaries()}

    assert "sqlite3.dll" in names
    assert any(name.startswith("libssl") for name in names)
    assert any(name.startswith("libcrypto") for name in names)
    assert any("ffi" in name for name in names)


def test_build_uses_package_hooks_without_collecting_pandas_test_modules(monkeypatch, tmp_path):
    import build_exe

    runtime_dll = tmp_path / "sqlite3.dll"
    runtime_dll.write_bytes(b"test runtime")
    monkeypatch.setattr(build_exe, "runtime_binaries", lambda expected_machine=None: [runtime_dll])
    command = build_exe.pyinstaller_command()

    assert "--collect-all" not in command
    assert "--add-data" in command
    assert "--add-binary" in command


def test_build_explicitly_collects_numpy_exception_module_required_by_pandas(monkeypatch):
    import numpy
    import build_exe

    monkeypatch.setattr(build_exe, "runtime_binaries", lambda expected_machine=None: [])
    command = build_exe.pyinstaller_command()

    hidden_import_index = command.index("--hidden-import")
    expected = "numpy._core._exceptions" if numpy.__version__.startswith("2.") else "numpy.core._exceptions"
    assert command[hidden_import_index + 1] == expected


def test_build_uses_ascii_executable_name_for_onefile_lazy_imports(monkeypatch):
    import build_exe

    monkeypatch.setattr(build_exe, "runtime_binaries", lambda expected_machine=None: [])
    command = build_exe.pyinstaller_command()

    name_index = command.index("--name")
    assert command[name_index + 1] == "PetrolStationApp"


def test_pyinstaller_command_accepts_a_distinct_name_and_build_dir(monkeypatch, tmp_path):
    import build_exe

    monkeypatch.setattr(build_exe, "runtime_binaries", lambda expected_machine=None: [])

    command = build_exe.pyinstaller_command(
        name="PetrolStationApp-Win7-x86",
        dist_dir=tmp_path / "deliverable",
        build_dir=tmp_path / "build",
    )

    assert command[command.index("--name") + 1] == "PetrolStationApp-Win7-x86"
    assert command[command.index("--distpath") + 1] == str(tmp_path / "deliverable")
    assert command[command.index("--workpath") + 1] == str(tmp_path / "build")
    assert command[command.index("--specpath") + 1] == str(tmp_path / "build")


def test_pyinstaller_command_appends_extra_binaries_without_mutating_input(monkeypatch, tmp_path):
    import build_exe

    runtime_binary = tmp_path / "sqlite3.dll"
    extra_binary = tmp_path / "ucrtbase.dll"
    monkeypatch.setattr(
        build_exe,
        "runtime_binaries",
        lambda expected_machine=None: [runtime_binary],
    )
    extra_binaries = [extra_binary]

    command = build_exe.pyinstaller_command(extra_binaries=extra_binaries)

    binary_values = [
        command[index + 1]
        for index, value in enumerate(command)
        if value == "--add-binary"
    ]
    assert binary_values == [f"{runtime_binary};.", f"{extra_binary};."]
    assert extra_binaries == [extra_binary]


def test_x86_python_org_openssl_dll_names_are_candidates():
    import build_exe

    assert "libssl-1_1.dll" in build_exe.REQUIRED_DLLS["ssl"]
    assert "libcrypto-1_1.dll" in build_exe.REQUIRED_DLLS["crypto"]


def _minimal_pe(
    machine=0x014C,
    optional_magic=0x010B,
    optional_size=0x00E0,
    pe_offset=0x40,
    number_sections=1,
):
    section_table_end = pe_offset + 24 + optional_size + number_sections * 40
    image = bytearray(max(0x40, section_table_end))
    image[:2] = b"MZ"
    image[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<H", image, pe_offset + 4, machine)
    struct.pack_into("<H", image, pe_offset + 6, number_sections)
    struct.pack_into("<H", image, pe_offset + 20, optional_size)
    if optional_size >= 2:
        struct.pack_into("<H", image, pe_offset + 24, optional_magic)
    struct.pack_into("<I", image, 0x3C, pe_offset)
    return bytes(image)


def _write_minimal_pe(path, machine=0x014C):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_minimal_pe(machine=machine))


def _make_runtime_directory(directory, machine=0x014C):
    for name in ("sqlite3.dll", "libssl-1_1.dll", "libcrypto-1_1.dll", "ffi.dll"):
        _write_minimal_pe(directory / name, machine=machine)


def test_runtime_binaries_select_python_org_i386_dlls(monkeypatch, tmp_path):
    import build_exe

    library_dir = tmp_path / "Python38-32" / "DLLs"
    _make_runtime_directory(library_dir)
    monkeypatch.setattr(build_exe, "_library_dirs", lambda: [library_dir])

    assert build_exe.runtime_binaries(expected_machine=0x014C) == [
        library_dir / "sqlite3.dll",
        library_dir / "libssl-1_1.dll",
        library_dir / "libcrypto-1_1.dll",
        library_dir / "ffi.dll",
    ]


def test_runtime_binaries_skip_x64_openssl_for_generic_i386_candidate(
    monkeypatch,
    tmp_path,
):
    import build_exe

    library_dir = tmp_path / "DLLs"
    _make_runtime_directory(library_dir)
    wrong_ssl = library_dir / "libssl-3-x64.dll"
    wrong_crypto = library_dir / "libcrypto-3-x64.dll"
    _write_minimal_pe(wrong_ssl, machine=0x8664)
    _write_minimal_pe(wrong_crypto, machine=0x8664)
    monkeypatch.setattr(build_exe, "_library_dirs", lambda: [library_dir])

    binaries = build_exe.runtime_binaries(expected_machine=0x014C)

    assert library_dir / "libssl-1_1.dll" in binaries
    assert library_dir / "libcrypto-1_1.dll" in binaries
    assert wrong_ssl not in binaries
    assert wrong_crypto not in binaries


def test_runtime_binaries_report_wrong_architecture_candidate(monkeypatch, tmp_path):
    import build_exe

    library_dir = tmp_path / "DLLs"
    _make_runtime_directory(library_dir)
    (library_dir / "libssl-1_1.dll").unlink()
    wrong_ssl = library_dir / "libssl-3-x64.dll"
    _write_minimal_pe(wrong_ssl, machine=0x8664)
    monkeypatch.setattr(build_exe, "_library_dirs", lambda: [library_dir])

    with pytest.raises(RuntimeError) as exc_info:
        build_exe.runtime_binaries(expected_machine=0x014C)

    assert str(wrong_ssl) in str(exc_info.value)
    assert "0x8664" in str(exc_info.value)


def test_pyinstaller_command_rejects_wrong_architecture_extra_binary(
    monkeypatch,
    tmp_path,
):
    import build_exe

    wrong_extra = tmp_path / "ucrtbase.dll"
    _write_minimal_pe(wrong_extra, machine=0x8664)
    monkeypatch.setattr(
        build_exe,
        "runtime_binaries",
        lambda expected_machine=None: [],
    )

    with pytest.raises(RuntimeError) as exc_info:
        build_exe.pyinstaller_command(
            extra_binaries=[wrong_extra],
            binary_machine=0x014C,
        )

    assert str(wrong_extra) in str(exc_info.value)
    assert "0x8664" in str(exc_info.value)


def test_pe_machine_rejects_invalid_file_with_path(tmp_path):
    from build_exe import pe_machine

    invalid = tmp_path / "invalid.dll"
    invalid.write_bytes(b"not a PE")

    with pytest.raises(RuntimeError) as exc_info:
        pe_machine(invalid)

    assert str(invalid) in str(exc_info.value)












































class _HealthResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.body


def test_desktop_launcher_server_ready_accepts_current_build(monkeypatch):
    import desktop_launcher

    response = _HealthResponse(
        ('{"build_id": "%s"}' % desktop_launcher.BUILD_ID).encode("utf-8")
    )
    monkeypatch.setattr(desktop_launcher, "urlopen", lambda *_args, **_kwargs: response)

    assert desktop_launcher.server_ready("http://127.0.0.1:8765") is True


def test_desktop_launcher_server_ready_rejects_old_build(monkeypatch):
    import desktop_launcher

    response = _HealthResponse(b'{"build_id": "old-build"}')
    monkeypatch.setattr(desktop_launcher, "urlopen", lambda *_args, **_kwargs: response)

    assert desktop_launcher.server_ready("http://127.0.0.1:8765") is False


def test_desktop_launcher_server_ready_rejects_invalid_json(monkeypatch):
    import desktop_launcher

    response = _HealthResponse(b"not-json")
    monkeypatch.setattr(desktop_launcher, "urlopen", lambda *_args, **_kwargs: response)

    assert desktop_launcher.server_ready("http://127.0.0.1:8765") is False


def test_desktop_launcher_server_ready_rejects_connection_failure(monkeypatch):
    import desktop_launcher

    def connection_failure(*_args, **_kwargs):
        raise OSError("connection failed")

    monkeypatch.setattr(desktop_launcher, "urlopen", connection_failure)

    assert desktop_launcher.server_ready("http://127.0.0.1:8765") is False


def test_desktop_launcher_browser_waits_for_current_build(monkeypatch):
    import desktop_launcher

    responses = iter(
        [
            _HealthResponse(b'{"build_id": "old-build"}'),
            _HealthResponse(
                ('{"build_id": "%s"}' % desktop_launcher.BUILD_ID).encode("utf-8")
            ),
        ]
    )
    opened_urls = []
    monkeypatch.setattr(desktop_launcher, "urlopen", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(desktop_launcher.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(desktop_launcher.webbrowser, "open", opened_urls.append)

    url = "http://127.0.0.1:8765"
    desktop_launcher.open_browser_when_ready(url)

    assert opened_urls == [desktop_launcher.browser_entry_url(url)]


def test_desktop_launcher_navigation_url_changes_with_asset_content(monkeypatch, tmp_path):
    import desktop_launcher

    (tmp_path / "index.html").write_text('<script src="/app.js?v=old"></script>', encoding="utf-8")
    asset = tmp_path / "app.js"
    asset.write_text("first", encoding="utf-8")
    monkeypatch.setattr(desktop_launcher, "bundled_resource_dir", lambda *_parts: tmp_path)
    first = desktop_launcher.browser_entry_url("http://127.0.0.1:8765")
    asset.write_text("second", encoding="utf-8")
    second = desktop_launcher.browser_entry_url("http://127.0.0.1:8765")
    assert first != second


def test_desktop_launcher_selects_next_port_when_old_build_occupies_base(monkeypatch):
    import desktop_launcher

    monkeypatch.setattr(desktop_launcher, "server_ready", lambda _url: False)
    monkeypatch.setattr(desktop_launcher, "port_available", lambda port: port == 8766)

    assert desktop_launcher.select_server_port(8765, max_ports=2) == (8766, False)


def test_desktop_launcher_reuses_current_build_on_a_scanned_port(monkeypatch):
    import desktop_launcher

    monkeypatch.setattr(
        desktop_launcher,
        "server_ready",
        lambda url: url == "http://127.0.0.1:8766",
    )
    monkeypatch.setattr(desktop_launcher, "port_available", lambda port: port == 8765)

    assert desktop_launcher.select_server_port(8765, max_ports=2) == (8766, True)


def test_windowed_launcher_redirects_missing_standard_streams(monkeypatch, tmp_path):
    import desktop_launcher

    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    with monkeypatch.context() as windowed_process:
        windowed_process.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))

        log_path = desktop_launcher.configure_windowed_logging()

        assert log_path == tmp_path / "runtime" / "desktop.log"
        assert sys.stdout is not None
        assert sys.stderr is not None
        assert log_path.exists()


def test_desktop_launcher_logs_build_identity_in_windowed_process(tmp_path):
    root = Path(__file__).resolve().parents[1]
    probe = "\n".join(
        [
            "import runpy",
            "import sys",
            "from pathlib import Path",
            "sys.stdout = None",
            "sys.stderr = None",
            "sys.executable = str(Path(sys.argv[1]) / 'pythonw.exe')",
            "runpy.run_path(sys.argv[2], run_name='desktop_launcher_probe')",
        ]
    )
    environment = os.environ.copy()
    environment["PETROL_STATION_HOME"] = str(tmp_path)
    environment["PYTHONPATH"] = str(root / "src")

    subprocess.run(
        [
            sys.executable,
            "-c",
            probe,
            str(tmp_path),
            str(root / "desktop_launcher.py"),
        ],
        cwd=root,
        env=environment,
        check=True,
        timeout=30,
    )

    log_text = (tmp_path / "runtime" / "desktop.log").read_text(encoding="utf-8")
    from petrol_station_app.build_info import BUILD_ID

    assert f"BUILD_ID={BUILD_ID}" in log_text.splitlines()


def test_windowed_launcher_supports_a_configurable_local_port(monkeypatch):
    import desktop_launcher

    monkeypatch.setenv("PETROL_STATION_PORT", "8080")

    assert desktop_launcher.local_port() == 8080


def test_source_launcher_uses_the_configured_local_test_port():
    root = Path(__file__).resolve().parents[1]
    start_script = (root / "start-app.bat").read_text(encoding="utf-8")
    server_script = (root / "run_server.py").read_text(encoding="utf-8")

    assert "set PETROL_STATION_PORT=8080" in start_script
    assert "http://127.0.0.1:8080" in start_script
    assert 'os.environ.get("PETROL_STATION_PORT", "8765")' in server_script


def test_windows7_readme_is_generated_with_current_scope_and_log_path(tmp_path):
    from build_exe import WINDOWS7_README_SOURCE, write_windows7_readme

    path = write_windows7_readme(tmp_path)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    text = path.read_text(encoding="utf-8-sig")
    assert text == WINDOWS7_README_SOURCE.read_text(encoding="utf-8")
    lines = {
        line.strip()
        for line in text.splitlines()
        if line.strip()
    }

    required_lines = {
        "Windows7通用版使用说明",
        "本程序是面向 Windows 7 SP1 的 32 位兼容候选版，供 32 位和 64 位 Windows 7 SP1 环境进行验收测试；两个环境均使用解压包内的 PetrolStationApp-Win7-x86.exe。",
        "本说明不构成兼容性通过声明。实际兼容性只能以当前交付包在目标环境中的验收记录为准；未执行的系统、浏览器或场景不得据此推断为已支持。",
        "通常无需管理员权限，也无需安装 Python。",
        "程序文件夹所在目录无需可写；数据目录必须可写。",
        r"先把交付的 PetrolStationApp-Win7-x86.zip 解压到一个固定位置（例如 D:\PetrolStationApp-Win7-x86），再进入解压后的文件夹，双击其中的 PetrolStationApp-Win7-x86.exe 启动。",
        "请保持解压后的整个文件夹完整：不要只把 EXE 单独拷出来运行，也不要删改同目录的运行库文件，程序依赖文件夹内的内容。",
        "启动后请等待浏览器自动打开，不要连续重复双击。",
        "新版会识别占用默认端口的旧后台，并自动后移到可用端口。",
        "但替换新版前仍建议先结束所有旧版同名进程，避免两个版本同时访问同一数据目录；替换新版时整体替换解压后的文件夹，不要新旧文件夹混用。",
        r"默认数据目录是 桌面\PetrolStationApp。",
        "删除班报会使与该班报关联的旧报表失效；必须重新上传班报，或明确跳过班报，然后重新生成报表。",
        r"标准 Desktop 目录不存在或不是文件夹时，数据目录回退为 %LOCALAPPDATA%\PetrolStationApp；如果 LOCALAPPDATA 也不可用，最终回退为 %USERPROFILE%\AppData\Local\PetrolStationApp。",
        "请备份实际使用的数据目录。",
        r"未打开页面时，请查看实际数据目录下的 runtime\desktop.log，并将该日志文件发给维护人员。",
        "程序端口会自动回退，无需您修改端口设置。",
        "关闭浏览器页面不等于退出后台程序。",
        "如需完全退出，请打开任务管理器，结束所有同名 PetrolStationApp-Win7-x86.exe 进程。",
        "如果曾连续或重复启动，任务管理器中可能有多个同名进程，请全部结束。",
        "本程序仅供本机离线使用，访问地址为 127.0.0.1。不要开放到局域网或互联网。",
        "Windows 7 和 Python 3.8 均已停止安全维护；请在受控的离线环境中使用，并妥善保管数据备份。",
        "本说明不承诺未经验证的 Windows 10 或 Windows 11 支持，也不提供任何非法 Windows 7 镜像或密钥说明。",
    }

    assert required_lines <= lines
    assert "重复双击不会重复启动后台" not in "\n".join(lines)
    assert "win7-x86-20260905-audit-remediation1" not in text
    assert "Windows7兼容性测试记录-2026-07-23.md" not in text



def test_win7_build_environment_requires_python_38(monkeypatch):
    import build_win7_x86

    monkeypatch.setattr(build_win7_x86.sys, "version_info", (3, 9))

    with pytest.raises(RuntimeError, match="Python 3.8"):
        build_win7_x86.validate_build_environment()



def test_win7_build_environment_requires_32_bit_python(monkeypatch):
    import build_win7_x86

    monkeypatch.setattr(build_win7_x86.sys, "version_info", (3, 8))
    monkeypatch.setattr(build_win7_x86.struct, "calcsize", lambda _format: 8)

    with pytest.raises(RuntimeError, match="32 位"):
        build_win7_x86.validate_build_environment()



def test_win7_build_environment_requires_exact_pyinstaller(monkeypatch):
    import build_win7_x86

    monkeypatch.setattr(build_win7_x86.sys, "version_info", (3, 8))
    monkeypatch.setattr(build_win7_x86.struct, "calcsize", lambda _format: 4)
    monkeypatch.setattr(build_win7_x86.importlib.metadata, "version", lambda _name: "6.0.0")

    with pytest.raises(RuntimeError, match=r"PyInstaller.*6\.0\.0.*5\.13\.2"):
        build_win7_x86.validate_build_environment()



def test_win7_build_environment_accepts_exact_toolchain(monkeypatch):
    import build_win7_x86

    monkeypatch.setattr(build_win7_x86.sys, "version_info", (3, 8))
    monkeypatch.setattr(build_win7_x86.struct, "calcsize", lambda _format: 4)
    monkeypatch.setattr(build_win7_x86.importlib.metadata, "version", lambda _name: "5.13.2")

    build_win7_x86.validate_build_environment()



def test_ucrt_candidates_prefer_override_then_versioned_x86_dirs(monkeypatch, tmp_path):
    import build_win7_x86

    override = tmp_path / "override" / "x86"
    kits = tmp_path / "Program Files (x86)"
    older = kits / "Windows Kits" / "10" / "Redist" / "10.0.19041.0" / "ucrt" / "DLLs" / "x86"
    newer = kits / "Windows Kits" / "10" / "Redist" / "10.0.22621.0" / "ucrt" / "DLLs" / "x86"
    wrong_arch = kits / "Windows Kits" / "10" / "Redist" / "99.0" / "ucrt" / "DLLs" / "x64"
    for directory in (override, older, newer, wrong_arch):
        directory.mkdir(parents=True)
    monkeypatch.setenv("UCRT_X86_DIR", str(override))
    monkeypatch.setenv("ProgramFiles(x86)", str(kits))

    assert build_win7_x86._ucrt_candidates() == [override, newer, older]



def _make_complete_ucrt(directory):
    import build_win7_x86

    directory.mkdir(parents=True)
    for name in build_win7_x86.UCRT_NAMES:
        _write_minimal_pe(directory / name)



def test_app_local_runtime_binaries_return_complete_runtime_in_stable_order(monkeypatch, tmp_path):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    dll_dir = python_dir / "DLLs"
    dll_dir.mkdir(parents=True)
    required_vc = python_dir / "vcruntime140.dll"
    optional_vc = dll_dir / "vcruntime140_1.dll"
    _write_minimal_pe(required_vc)
    _write_minimal_pe(optional_vc)
    ucrt_dir = tmp_path / "ucrt" / "x86"
    _make_complete_ucrt(ucrt_dir)
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setattr(build_win7_x86, "_ucrt_candidates", lambda: [ucrt_dir])

    assert build_win7_x86.app_local_runtime_binaries() == [
        required_vc,
        optional_vc,
        *(ucrt_dir / name for name in build_win7_x86.UCRT_NAMES),
    ]



def test_app_local_runtime_binaries_report_missing_vcruntime(monkeypatch, tmp_path):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    (python_dir / "DLLs").mkdir(parents=True)
    ucrt_dir = tmp_path / "ucrt" / "x86"
    _make_complete_ucrt(ucrt_dir)
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setattr(build_win7_x86, "_ucrt_candidates", lambda: [ucrt_dir])

    with pytest.raises(RuntimeError, match="vcruntime140.dll"):
        build_win7_x86.app_local_runtime_binaries()



def test_app_local_runtime_binaries_report_each_missing_ucrt_file(monkeypatch, tmp_path):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    python_dir.mkdir()
    _write_minimal_pe(python_dir / "vcruntime140.dll")
    ucrt_dir = tmp_path / "ucrt" / "x86"
    _make_complete_ucrt(ucrt_dir)
    missing_names = [build_win7_x86.UCRT_NAMES[0], build_win7_x86.UCRT_NAMES[-1]]
    for name in missing_names:
        (ucrt_dir / name).unlink()
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setattr(build_win7_x86, "_ucrt_candidates", lambda: [ucrt_dir])

    with pytest.raises(RuntimeError) as exc_info:
        build_win7_x86.app_local_runtime_binaries()

    for name in missing_names:
        assert name in str(exc_info.value)



def test_app_local_runtime_binaries_fall_back_to_next_complete_ucrt(monkeypatch, tmp_path):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    python_dir.mkdir()
    _write_minimal_pe(python_dir / "vcruntime140.dll")
    incomplete_ucrt = tmp_path / "ucrt-newer" / "x86"
    incomplete_ucrt.mkdir(parents=True)
    _write_minimal_pe(incomplete_ucrt / "ucrtbase.dll")
    complete_ucrt = tmp_path / "ucrt-older" / "x86"
    _make_complete_ucrt(complete_ucrt)
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setattr(
        build_win7_x86,
        "_ucrt_candidates",
        lambda: [incomplete_ucrt, complete_ucrt],
    )

    binaries = build_win7_x86.app_local_runtime_binaries()

    assert binaries[1:] == [
        complete_ucrt / name for name in build_win7_x86.UCRT_NAMES
    ]



def test_app_local_runtime_binaries_skip_x64_vcruntime_and_ucrt(
    monkeypatch,
    tmp_path,
):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    wrong_vc = python_dir / "vcruntime140.dll"
    right_vc = python_dir / "DLLs" / "vcruntime140.dll"
    _write_minimal_pe(wrong_vc, machine=0x8664)
    _write_minimal_pe(right_vc)
    wrong_ucrt = tmp_path / "override" / "x86"
    right_ucrt = tmp_path / "sdk" / "x86"
    _make_complete_ucrt(wrong_ucrt)
    _write_minimal_pe(wrong_ucrt / build_win7_x86.UCRT_NAMES[0], machine=0x8664)
    _make_complete_ucrt(right_ucrt)
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setenv("UCRT_X86_DIR", str(wrong_ucrt))
    monkeypatch.setattr(
        build_win7_x86,
        "_ucrt_candidates",
        lambda: [wrong_ucrt, right_ucrt],
    )

    binaries = build_win7_x86.app_local_runtime_binaries()

    assert binaries[0] == right_vc
    assert binaries[1:] == [
        right_ucrt / name for name in build_win7_x86.UCRT_NAMES
    ]



def test_app_local_runtime_binaries_report_x64_ucrt_file(monkeypatch, tmp_path):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    _write_minimal_pe(python_dir / "vcruntime140.dll")
    ucrt_dir = tmp_path / "ucrt" / "x86"
    _make_complete_ucrt(ucrt_dir)
    wrong_ucrt = ucrt_dir / "ucrtbase.dll"
    _write_minimal_pe(wrong_ucrt, machine=0x8664)
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setattr(build_win7_x86, "_ucrt_candidates", lambda: [ucrt_dir])

    with pytest.raises(RuntimeError) as exc_info:
        build_win7_x86.app_local_runtime_binaries()

    assert str(wrong_ucrt) in str(exc_info.value)
    assert "0x8664" in str(exc_info.value)



@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("missing", "不存在"),
        ("file", "不是目录"),
    ],
)
def test_app_local_runtime_binaries_report_invalid_ucrt_override(
    monkeypatch,
    tmp_path,
    kind,
    reason,
):
    import build_win7_x86

    python_dir = tmp_path / "Python38-32"
    _write_minimal_pe(python_dir / "vcruntime140.dll")
    override = tmp_path / "invalid-override"
    if kind == "file":
        override.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(build_win7_x86.sys, "base_prefix", str(python_dir))
    monkeypatch.setenv("UCRT_X86_DIR", str(override))
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)

    with pytest.raises(RuntimeError) as exc_info:
        build_win7_x86.app_local_runtime_binaries()

    assert str(override) in str(exc_info.value)
    assert reason in str(exc_info.value)



def test_validate_pe32_accepts_i386_pe32(tmp_path):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(_minimal_pe())

    build_win7_x86.validate_pe32(executable)



def test_validate_pe32_rejects_amd64_machine(tmp_path):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(_minimal_pe(machine=0x8664))

    with pytest.raises(RuntimeError, match=r"0x8664.*0x014C"):
        build_win7_x86.validate_pe32(executable)



def test_validate_pe32_rejects_pe32_plus_optional_header(tmp_path):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(_minimal_pe(optional_magic=0x020B))

    with pytest.raises(RuntimeError, match=r"0x020B.*0x010B"):
        build_win7_x86.validate_pe32(executable)



@pytest.mark.parametrize("optional_size", [2, 28, 95])
def test_validate_pe32_rejects_short_pe32_optional_header(tmp_path, optional_size):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(_minimal_pe(optional_size=optional_size))

    with pytest.raises(RuntimeError, match="Optional Header"):
        build_win7_x86.validate_pe32(executable)



def test_validate_pe32_rejects_truncated_section_table(tmp_path):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(_minimal_pe()[:-1])

    with pytest.raises(RuntimeError, match="section|Section|节表|截断"):
        build_win7_x86.validate_pe32(executable)



def test_validate_pe32_rejects_image_without_sections(tmp_path):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(_minimal_pe(number_sections=0))

    with pytest.raises(RuntimeError, match="section|Section|节"):
        build_win7_x86.validate_pe32(executable)



@pytest.mark.parametrize(
    "contents",
    [
        b"",
        b"MZ",
        b"MZ" + b"\0" * 60,
        _minimal_pe(optional_size=0),
        _minimal_pe(pe_offset=2),
        b"not-a-pe",
    ],
)
def test_validate_pe32_reports_truncated_or_invalid_files(tmp_path, contents):
    import build_win7_x86

    executable = tmp_path / "app.exe"
    executable.write_bytes(contents)

    with pytest.raises(RuntimeError, match="PE|DOS|截断|无效"):
        build_win7_x86.validate_pe32(executable)



def test_win7_main_cleans_only_its_build_dir_and_app_package(monkeypatch, tmp_path):
    import build_win7_x86

    dist_dir = tmp_path / "deliverable"
    build_dir = tmp_path / "build" / "pyinstaller-win7-x86"
    app_dir = dist_dir / "PetrolStationApp-Win7-x86"
    target = app_dir / "PetrolStationApp-Win7-x86.exe"
    dist_dir.mkdir()
    build_dir.mkdir(parents=True)
    app_dir.mkdir()
    target.write_bytes(b"old target")
    stale_zip = dist_dir / "PetrolStationApp-Win7-x86.zip"
    stale_zip.write_bytes(b"old zip")
    existing_x64 = dist_dir / "PetrolStationApp.exe"
    existing_x64.write_bytes(b"keep me")
    existing_x64_zip = dist_dir / "PetrolStationApp.zip"
    existing_x64_zip.write_bytes(b"keep me")
    (dist_dir / "other.txt").write_text("keep me", encoding="utf-8")
    extra_binaries = [tmp_path / "vcruntime140.dll"]
    calls = []
    monkeypatch.setattr(build_win7_x86, "build_frontend", lambda: calls.append("frontend"))
    monkeypatch.setattr(build_win7_x86, "inject_build_id", lambda prefix: f"{prefix}-test")
    monkeypatch.setattr(build_win7_x86, "write_build_id_file", lambda d, b: Path("/tmp/_build_id"))
    monkeypatch.setattr(build_win7_x86, "require_committed_release_inputs", lambda: "a" * 40)
    monkeypatch.setattr(build_win7_x86, "write_source_commit_file", lambda d, c: Path("/tmp/_source_commit"))

    monkeypatch.setattr(build_win7_x86, "DIST_DIR", dist_dir)
    monkeypatch.setattr(build_win7_x86, "WIN7_BUILD_DIR", build_dir)
    monkeypatch.setattr(build_win7_x86, "validate_build_environment", lambda: calls.append("environment"))
    monkeypatch.setattr(build_win7_x86, "app_local_runtime_binaries", lambda: extra_binaries)

    def fake_command(**kwargs):
        calls.append(("command", kwargs))
        return ["pyinstaller"]

    def fake_run(command, check):
        calls.append(("run", command, check, target.exists()))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"new target")

    monkeypatch.setattr(build_win7_x86, "pyinstaller_command", fake_command)
    monkeypatch.setattr(build_win7_x86.subprocess, "run", fake_run)
    monkeypatch.setattr(build_win7_x86, "validate_pe32", lambda path: calls.append(("pe", path)))
    monkeypatch.setattr(
        build_win7_x86,
        "write_windows7_readme",
        lambda directory: calls.append(("readme", directory)),
    )
    monkeypatch.setattr(
        build_win7_x86,
        "package_zip",
        lambda directory: calls.append(("zip", directory)),
    )

    build_win7_x86.main()

    assert calls == [
        "environment",
        "frontend",
        (
            "command",
            {
                "name": "PetrolStationApp-Win7-x86",
                "dist_dir": dist_dir,
                "build_dir": build_dir,
                "extra_binaries": extra_binaries,
                "binary_machine": 0x014C,
            },
        ),
        ("run", ["pyinstaller", "--add-data", "/tmp/_build_id;petrol_station_app/static", "--add-data", "/tmp/_source_commit;petrol_station_app/static"], True, False),
        ("pe", target),
        ("readme", app_dir),
        ("zip", app_dir),
    ]
    assert not build_dir.exists()
    assert target.read_bytes() == b"new target"
    assert not stale_zip.exists()
    assert existing_x64.read_bytes() == b"keep me"
    assert existing_x64_zip.read_bytes() == b"keep me"
    assert (dist_dir / "other.txt").read_text(encoding="utf-8") == "keep me"



def test_win7_requirements_pin_legacy_runtime_without_native_uvicorn_extras():
    root = Path(__file__).resolve().parents[1]
    lines = (root / "requirements-win7-x86.txt").read_text(encoding="utf-8").splitlines()
    parsed = [Requirement(line) for line in lines if line.strip() and not line.lstrip().startswith("#")]
    names = [canonicalize_name(requirement.name) for requirement in parsed]

    assert len(names) == len(set(names)), "requirements must not contain duplicate packages"

    actual = {
        canonicalize_name(requirement.name): (str(requirement.specifier), tuple(sorted(requirement.extras)))
        for requirement in parsed
    }
    expected = {
        "fastapi": ("==0.115.6", ()),
        "starlette": ("==0.41.3", ()),
        "pydantic": ("==2.6.1", ()),
        "pydantic-core": ("==2.16.2", ()),
        "annotated-types": ("==0.7.0", ()),
        "eval-type-backport": ("==0.2.2", ()),
        "typing-extensions": ("==4.12.2", ()),
        "anyio": ("==4.5.2", ()),
        "exceptiongroup": ("==1.2.2", ()),
        "idna": ("==3.10", ()),
        "sniffio": ("==1.3.1", ()),
        "uvicorn": ("==0.32.1", ()),
        "h11": ("==0.14.0", ()),
        "click": ("==8.1.8", ()),
        "colorama": ("==0.4.6", ()),
        "pandas": ("==2.0.3", ()),
        "numpy": ("==1.24.4", ()),
        "python-dateutil": ("==2.9.0.post0", ()),
        "pytz": ("==2025.2", ()),
        "tzdata": ("==2025.2", ()),
        "six": ("==1.17.0", ()),
        "openpyxl": ("==3.1.5", ()),
        "et-xmlfile": ("==2.0.0", ()),
        "xlrd": ("==2.0.1", ()),
        "python-multipart": ("==0.0.20", ()),
        "pyinstaller": ("==5.13.2", ()),
        "pyinstaller-hooks-contrib": ("==2023.10", ()),
        "altgraph": ("==0.17.4", ()),
        "pefile": ("==2023.2.7", ()),
        "pywin32-ctypes": ("==0.2.3", ()),
        "setuptools": ("==69.5.1", ()),
    }

    assert actual == expected
    assert actual["uvicorn"][1] == ()
    assert "httptools" not in actual



def test_win7_x86_powershell_builder_preflights_and_checks_python_calls():
    root = Path(__file__).resolve().parents[1]
    script = (root / "tools" / "build_win7_x86.ps1").read_text(encoding="utf-8")

    for required in (
        "requirements-win7-x86.txt",
        "build_win7_x86.py",
        "struct.calcsize('P')",
        ".win7-x86",
        "PYTHON38_X86",
        "compileall",
        "$LASTEXITCODE",
        "PYTHONPATH",
    ):
        assert required in script

    compileall_index = script.index("compileall")
    for target in (
        "desktop_launcher.py",
        "run_server.py",
        "build_exe.py",
        "build_win7_x86.py",
        "'src'",
    ):
        assert target in script
    assert compileall_index < script.index("@('-m', 'pip', 'install', '--upgrade'")
    assert compileall_index < script.index("@('-m', 'pip', 'install', '-r'")
    assert compileall_index < script.index("Invoke-CheckedPython -Exe $VenvPython -Arguments @($BuildScript)")
    assert "function Invoke-CheckedPython" in script
    assert "& $Exe @Arguments" in script
    assert "if ($LASTEXITCODE -ne 0)" in script
    assert "throw" in script
    direct_python_calls = [line.strip() for line in script.splitlines() if "& $" in line]
    assert direct_python_calls == ["& $Exe @Arguments"]
    assert script.count("Invoke-CheckedPython -Exe") == 8
    assert "PSNativeCommandUseErrorActionPreference" not in script



def test_win7_x86_powershell_builder_uses_unoptimizable_python_checks():
    root = Path(__file__).resolve().parents[1]
    script = (root / "tools" / "build_win7_x86.ps1").read_text(encoding="utf-8")

    assert "assert" not in script
    assert "sys.exit" in script or "raise SystemExit" in script
    assert "Invoke-CheckedPython -Exe $SourcePython -Arguments @('-c', $ArchitectureCheck)" in script
    assert script.count("Invoke-CheckedPython -Exe $VenvPython -Arguments @('-c',") == 2



def test_win7_x86_powershell_builder_uses_local_venv_for_unc_project_paths():
    root = Path(__file__).resolve().parents[1]
    script = (root / "tools" / "build_win7_x86.ps1").read_text(encoding="utf-8")

    assert "$Root.StartsWith('\\\\')" in script
    assert "$env:LOCALAPPDATA" in script
    assert "PetrolStationBuild" in script
    assert "WIN7_X86_VENV" in script


def test_build_line_id_uses_line_prefix_date_and_head(monkeypatch):
    import build_exe

    monkeypatch.delenv("PETROL_SOURCE_COMMIT", raising=False)
    monkeypatch.delenv("PETROL_SOURCE_MANIFEST", raising=False)
    monkeypatch.delenv("PETROL_BUILD_ID", raising=False)
    monkeypatch.setattr(build_exe.subprocess, "check_output", lambda *a, **k: "abc1234" + "a" * 33 + "\n")

    build_id = build_exe.build_line_id("win7-x86")

    assert build_id.startswith("win7-x86-")
    assert build_id.endswith("-abc1234")


def test_build_line_id_refuses_unidentified_source_when_git_unavailable(monkeypatch):
    import build_exe

    def no_git(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr(build_exe.subprocess, "check_output", no_git)
    monkeypatch.delenv("PETROL_SOURCE_COMMIT", raising=False)
    monkeypatch.delenv("PETROL_SOURCE_MANIFEST", raising=False)
    monkeypatch.delenv("PETROL_BUILD_ID", raising=False)
    with pytest.raises(RuntimeError, match="禁止 nogit"):
        build_exe.build_line_id("win-x64")


def test_inject_build_id_sets_env_for_child_processes(monkeypatch):
    import build_exe

    monkeypatch.delenv("PETROL_SOURCE_COMMIT", raising=False)
    monkeypatch.delenv("PETROL_SOURCE_MANIFEST", raising=False)
    monkeypatch.setattr(build_exe.subprocess, "check_output", lambda *a, **k: "abc1234" + "a" * 33 + "\n")
    old = os.environ.pop("PETROL_BUILD_ID", None)
    try:
        build_id = build_exe.inject_build_id("win7-x86")
        assert os.environ["PETROL_BUILD_ID"] == build_id
    finally:
        os.environ.pop("PETROL_BUILD_ID", None)
        if old is not None:
            os.environ["PETROL_BUILD_ID"] = old


def test_skip_frontend_build_accepts_clean_committed_assets(monkeypatch):
    import build_exe

    class Completed:
        stdout = ""

    monkeypatch.setattr(build_exe.subprocess, "run", lambda *a, **k: Completed())
    build_exe.require_committed_frontend_assets()


def test_skip_frontend_build_rejects_dirty_frontend_sources(monkeypatch):
    import build_exe

    class StatusResult:
        stdout = " M frontend/report-preview.js\n"

    def fake_run(command, *args, **kwargs):
        if "--porcelain" in command:
            return StatusResult()
        if "--name-status" in command:
            class NameStatus:
                stdout = "M\tfrontend/report-preview.js\n"

            return NameStatus()

        class Numstat:
            stdout = "3\t1\tfrontend/report-preview.js\n"

        return Numstat()

    monkeypatch.setattr(build_exe.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="无未提交修改"):
        build_exe.require_committed_frontend_assets()


def test_skip_frontend_build_rejects_deleted_frontend_sources(monkeypatch):
    import build_exe

    class StatusResult:
        stdout = " D frontend/report-preview.js\n"

    def fake_run(command, *args, **kwargs):
        if "--porcelain" in command:
            return StatusResult()
        if "--name-status" in command:
            class NameStatus:
                stdout = "D\tfrontend/report-preview.js\n"

            return NameStatus()

        class Numstat:
            stdout = "0\t0\tfrontend/report-preview.js\n"

        return Numstat()

    monkeypatch.setattr(build_exe.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="无未提交修改"):
        build_exe.require_committed_frontend_assets()


def test_skip_frontend_build_treats_stat_only_changes_as_clean(monkeypatch):
    import build_exe

    class StatusResult:
        stdout = " M src/petrol_station_app/static/app.js\n"

    def fake_run(command, *args, **kwargs):
        if "--porcelain" in command:
            return StatusResult()
        if "--name-status" in command:
            class NameStatus:
                stdout = "M\tsrc/petrol_station_app/static/app.js\n"

            return NameStatus()

        class Numstat:
            stdout = "0\t0\tsrc/petrol_station_app/static/app.js\n"

        return Numstat()

    monkeypatch.setattr(build_exe.subprocess, "run", fake_run)
    build_exe.require_committed_frontend_assets()


def test_skip_frontend_build_requires_git(monkeypatch):
    import build_exe

    def no_git(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr(build_exe.subprocess, "run", no_git)

    monkeypatch.delenv("PETROL_SOURCE_COMMIT", raising=False)
    monkeypatch.delenv("PETROL_SOURCE_MANIFEST", raising=False)
    with pytest.raises(RuntimeError, match="需要 Git 或完整来源清单"):
        build_exe.require_committed_frontend_assets()


def test_write_build_id_file_stores_id_for_bundling(tmp_path):
    from build_exe import write_build_id_file

    target = write_build_id_file(tmp_path / "work", "win7-x86-20260927-abc1234")

    assert target == tmp_path / "work" / "_build_id"
    assert target.read_text(encoding="utf-8") == "win7-x86-20260927-abc1234\n"


def test_build_info_prefers_bundled_build_id(monkeypatch, tmp_path):
    import importlib

    from petrol_station_app import build_info

    (tmp_path / "_build_id").write_text("win7-x86-20260927-abc1234\n", encoding="utf-8")
    monkeypatch.setattr("petrol_station_app.paths.bundled_resource_dir", lambda *parts: tmp_path)
    monkeypatch.setenv("PETROL_BUILD_ID", "win-x64-should-lose")
    try:
        importlib.reload(build_info)
        assert build_info.BUILD_ID == "win7-x86-20260927-abc1234"
    finally:
        monkeypatch.undo()
        importlib.reload(build_info)


def test_build_info_env_fallback_without_bundled_id(monkeypatch, tmp_path):
    import importlib

    from petrol_station_app import build_info

    monkeypatch.setattr("petrol_station_app.paths.bundled_resource_dir", lambda *parts: tmp_path / "absent")
    monkeypatch.setenv("PETROL_BUILD_ID", "win7-x86-env")
    try:
        importlib.reload(build_info)
        assert build_info.BUILD_ID == "win7-x86-env"
    finally:
        monkeypatch.undo()
        importlib.reload(build_info)


def test_build_info_defaults_to_dev_source_run(monkeypatch, tmp_path):
    import importlib

    from petrol_station_app import build_info

    monkeypatch.setattr("petrol_station_app.paths.bundled_resource_dir", lambda *parts: tmp_path / "absent")
    monkeypatch.delenv("PETROL_BUILD_ID", raising=False)
    try:
        importlib.reload(build_info)
        assert build_info.BUILD_ID == "dev-source-run"
    finally:
        monkeypatch.undo()
        importlib.reload(build_info)
