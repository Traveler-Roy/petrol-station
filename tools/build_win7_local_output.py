"""Build the Win7 x86 executable from a UNC workspace into local Windows storage.

PyInstaller needs a local Windows work directory when the source project is accessed
through WSL's UNC share.  The final executable is copied to deliverable separately.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_APP_DATA = Path(os.environ["LOCALAPPDATA"]) / "PetrolStationBuild"

sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import build_win7_x86  # noqa: E402


build_win7_x86.DIST_DIR = LOCAL_APP_DATA / "dist"
build_win7_x86.WIN7_BUILD_DIR = LOCAL_APP_DATA / "pyinstaller-work"


if __name__ == "__main__":
    build_win7_x86.main()
