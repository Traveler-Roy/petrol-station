"""Build either Windows architecture into isolated local Windows storage.

Keep PyInstaller work files off WSL UNC paths. Each version, architecture and
source commit owns a separate output directory; previous packages stay intact.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import build_exe  # noqa: E402
import build_win7_x86  # noqa: E402
from tools.release_source import full_commit, validated_source_commit  # noqa: E402


def local_build_paths(line, commit, local_app_data=None):
    if line not in ("win-x64", "win7-x86"):
        raise RuntimeError("Unsupported Windows architecture: " + line)
    full_commit(commit)
    directory = local_app_data or os.environ.get("LOCALAPPDATA")
    if not directory:
        raise RuntimeError("LOCALAPPDATA is required for isolated Windows build output.")
    if not Path(directory).is_absolute() or str(directory).startswith("\\\\"):
        raise RuntimeError("LOCALAPPDATA must identify an absolute local directory, not a relative or UNC path.")
    base = Path(directory) / "PetrolStationBuild" / "3.0.0-test.5" / line / commit
    return {"root": base, "dist": base / "dist", "work": base / "pyinstaller-work", "delivery": base / "delivery"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=("win7-x86", "win-x64"), default="win7-x86")
    args = parser.parse_args()
    commit = validated_source_commit(PROJECT_ROOT)
    locations = local_build_paths(args.arch, commit)
    if args.arch == "win7-x86":
        build_win7_x86.DIST_DIR = locations["dist"]
        build_win7_x86.WIN7_BUILD_DIR = locations["work"]
        builder, name = build_win7_x86, build_win7_x86.NAME
    else:
        build_exe.DIST_DIR = locations["dist"]
        build_exe.BUILD_DIR = locations["work"]
        builder, name = build_exe, "PetrolStationApp"
    builder.main()
    archive = locations["dist"] / (name + ".zip")
    destination_dir = Path(os.environ.get("PETROL_DELIVERY_DIR", "").strip() or locations["delivery"])
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / archive.name
    if destination.resolve() != archive.resolve():
        shutil.copy2(archive, destination)
    print("SOURCE_COMMIT=" + commit)
    print(f"已复制交付压缩包：{destination}")
    print("安装程序输入目录：" + str(locations["dist"] / name))


if __name__ == "__main__":
    main()
