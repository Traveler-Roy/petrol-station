from pathlib import Path
import sys
import os

import uvicorn


ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "runtime"
LOG_DIR.mkdir(exist_ok=True)
sys.stdout = (LOG_DIR / "server.out.log").open("a", encoding="utf-8")
sys.stderr = (LOG_DIR / "server.err.log").open("a", encoding="utf-8")

sys.path.insert(0, str(ROOT / "src"))

if __name__ == "__main__":
    port = int(os.environ.get("PETROL_STATION_PORT", "8765"))
    uvicorn.run("petrol_station_app.app:app", host="127.0.0.1", port=port, access_log=False)
