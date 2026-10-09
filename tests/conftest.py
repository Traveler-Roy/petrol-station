from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile


TEST_HOME = Path(tempfile.gettempdir()) / "petrol-station-app-pytest"
os.environ["PETROL_STATION_HOME"] = str(TEST_HOME)


def pytest_sessionstart(session) -> None:
    shutil.rmtree(TEST_HOME, ignore_errors=True)
    TEST_HOME.mkdir(parents=True, exist_ok=True)
