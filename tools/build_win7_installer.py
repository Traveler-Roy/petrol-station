"""Build the Win7 x86 folder, ZIP and Inno installer in a dedicated output root.

Run with the pinned Windows Python 3.8 x86 environment. The source checkout
must be committed when PETROL_SKIP_FRONTEND_BUILD=1 is set.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--iscc", type=Path)
    args = parser.parse_args()
    output = args.output_root.resolve()
    # Never reuse a directory containing a previous release or business data.
    if output.exists() and any(output.iterdir()):
        raise SystemExit("Output root must be empty; select a new build directory.")
    compiler = args.iscc or Path(os.environ["LOCALAPPDATA"]) / "Programs/Inno Setup 6/ISCC.exe"
    if not compiler.is_file():
        raise SystemExit("Inno Setup 6 compiler was not found.")
    import build_exe
    import build_win7_x86

    build_win7_x86.DIST_DIR = output / "artifacts"
    build_win7_x86.WIN7_BUILD_DIR = output / "pyinstaller-work"
    build_exe.WINDOWS7_README_SOURCE = ROOT / "docs/delivery/Win7安装版说明.txt"
    build_win7_x86.main()
    app_dir = build_win7_x86.DIST_DIR / build_win7_x86.NAME
    recipe = output / "PetrolStationApp-Win7.iss"
    shutil.copy2(ROOT / "installer/PetrolStationApp-Win7.iss", recipe)
    subprocess.run([
        str(compiler), "/DAppSourceDir=" + str(app_dir),
        "/DInstallerOutputDir=" + str(build_win7_x86.DIST_DIR), str(recipe),
    ], check=True)


if __name__ == "__main__":
    main()
