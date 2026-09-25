"""Build the Win7 x86 package from a UNC workspace into local Windows storage.

PyInstaller needs a local Windows work directory when the source project is accessed
through WSL's UNC share.  The final zip is copied to the delivery output directory
(PETROL_DELIVERY_DIR environment variable, default: project deliverable/).
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_APP_DATA = Path(os.environ["LOCALAPPDATA"]) / "PetrolStationBuild"

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import build_exe  # noqa: E402
import build_win7_x86  # noqa: E402


build_win7_x86.DIST_DIR = LOCAL_APP_DATA / "dist"
build_win7_x86.WIN7_BUILD_DIR = LOCAL_APP_DATA / "pyinstaller-work"


if __name__ == "__main__":
    build_win7_x86.main()
    archive = build_win7_x86.DIST_DIR / f"{build_win7_x86.NAME}.zip"
    destination_dir = build_exe.delivery_dir()
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / archive.name
    shutil.copy2(archive, destination)
    print(f"已复制交付压缩包：{destination}")
