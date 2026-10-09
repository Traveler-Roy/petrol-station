"""Capture runtime identity evidence for a registered delivery package.

Launches the packaged executable in an isolated data directory, waits for the
/api/health endpoint, and writes an evidence JSON containing the real capture
time, ZIP/EXE SHA-256 hashes, the port, and the raw health response. The
evidence is referenced from the release manifest's runtime_identity block and
verified by tools/verify_release.py.

Run on the build host (Windows interop from WSL works). The tool refuses to
run while PETROL_BUILD_ID is set in the environment, so the captured identity
proves the in-bundle value rather than an external override.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen
import zipfile


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def zip_exe_sha256(zip_path: Path, exe_name: str) -> str:
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            normalized = member.replace("\\", "/")
            if normalized.endswith("/" + exe_name) or normalized == exe_name:
                return hashlib.sha256(archive.read(member)).hexdigest()
    raise SystemExit(f"ZIP 中找不到启动 EXE：{exe_name}")


def wait_for_health(port: int, timeout_seconds: int) -> dict:
    deadline = time.monotonic() + timeout_seconds
    last_error = "未发起请求"
    while time.monotonic() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))
        except (OSError, URLError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            time.sleep(2)
    raise SystemExit(f"等待 /api/health 超时：{last_error}")


def terminate_process(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
        )
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def capture(exe: Path, zip_path: Path, exe_name: str, expected_build_id: str,
            port: int, timeout_seconds: int) -> dict:
    if os.environ.get("PETROL_BUILD_ID"):
        raise SystemExit("拒绝采集：环境中存在 PETROL_BUILD_ID，无法证明包内固化标识")
    zip_digest = sha256_file(zip_path)
    bundled_exe_digest = zip_exe_sha256(zip_path, exe_name)
    on_disk_digest = sha256_file(exe)
    if on_disk_digest != bundled_exe_digest:
        raise SystemExit("启动 EXE 与 ZIP 内 EXE 哈希不一致：先重新解包或重建交付包")

    home = Path(tempfile.mkdtemp(prefix="petrol-runtime-check-"))
    env = os.environ.copy()
    env.pop("PETROL_BUILD_ID", None)
    env["PETROL_STATION_HOME"] = str(home)
    env["PETROL_STATION_PORT"] = str(port)
    env["BROWSER"] = "false"
    process = subprocess.Popen(
        [str(exe)],
        cwd=str(exe.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    response = None
    try:
        response = wait_for_health(port, timeout_seconds)
    finally:
        terminate_process(process)
        shutil.rmtree(home, ignore_errors=True)

    actual_build_id = (response or {}).get("build_id")
    return {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "method": "无外部 PETROL_BUILD_ID 启动打包 EXE（PETROL_STATION_HOME 隔离、BROWSER=false），轮询 /api/health 并记录原始响应；结束后 taskkill 结束进程树",
        "external_petrol_build_id": None,
        "zip": {"path": str(zip_path), "sha256": zip_digest},
        "exe_sha256": bundled_exe_digest,
        "port": port,
        "endpoint": f"http://127.0.0.1:{port}/api/health",
        "response": response,
        "build_id": actual_build_id,
        "expected_build_id": expected_build_id,
        "matches_manifest": actual_build_id == expected_build_id,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True, help="打包目录中的启动 EXE")
    parser.add_argument("--zip", type=Path, required=True, help="对应交付 ZIP")
    parser.add_argument("--exe-name", help="ZIP 内启动 EXE 名（缺省取 --exe 文件名）")
    parser.add_argument("--build-id", help="清单登记的 build_id（缺省从 --manifest 读取）")
    parser.add_argument("--manifest", type=Path, help="登记清单 JSON")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--output", type=Path, required=True, help="证据 JSON 输出路径")
    args = parser.parse_args()

    expected = args.build_id
    if expected is None and args.manifest:
        expected = json.loads(args.manifest.read_text(encoding="utf-8"))["build_id"]
    if expected is None:
        parser.error("请提供 --build-id 或 --manifest")
    exe_name = args.exe_name or args.exe.name

    evidence = capture(args.exe, args.zip, exe_name, expected, args.port, args.timeout)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    return 0 if evidence["matches_manifest"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
