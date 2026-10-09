# Win7 Upload Empty-Store Diagnostics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prevent HTTP 500 when a reconstructed business day has no convenience-store rows, and add privacy-safe diagnostics plus a build identifier for Win7/Win11 comparison.

**Architecture:** Normalize each order category into a stable payment-summary schema before pandas column selection, treating an empty category as zero without warning and a non-empty category missing `实付金额` as zero with a warning. Add a small diagnostics module that logs only file metadata, environment metadata, business-day row counts, and escaped column names; expose the same build identifier through `/api/health` and the desktop startup log.

**Tech Stack:** Python 3.8-compatible syntax, pandas 2.0.3, FastAPI 0.115.6, pytest, PyInstaller 5.13.2, PowerShell 5.1.

---

## File Structure

- Create `src/petrol_station_app/build_info.py` — one immutable build identifier shared by API and launcher.
- Create `src/petrol_station_app/diagnostics.py` — privacy-safe order-import diagnostic formatting and logging.
- Modify `src/petrol_station_app/analytics.py` — normalize payment-summary frames and handle missing amount columns.
- Modify `src/petrol_station_app/app.py` — emit import diagnostics and return the build identifier from health.
- Modify `desktop_launcher.py` — write the build identifier at process startup.
- Modify `tests/test_analytics.py` — unit regressions for empty and schema-deficient convenience-store frames.
- Modify `tests/test_api.py` — multi-business-day upload regression and health build identifier.
- Create `tests/test_diagnostics.py` — diagnostic content and privacy tests.
- Modify `deliverable/Windows7使用说明.txt` — tell testers how to report the build identifier and diagnostic line.
- Modify `docs/Windows7兼容性测试记录-2026-07-23.md` — record the new candidate hash and Win7 upload-fix verification rows after build.

The workspace is not a valid Git repository. Do not initialize one and do not claim commits; preserve each passing test command as the implementation checkpoint.

### Task 1: Stabilize dashboard payment inputs

**Files:**
- Modify: `src/petrol_station_app/analytics.py:53-69,94-160`
- Test: `tests/test_analytics.py`

- [ ] **Step 1: Write the failing empty-store unit test**

Add:

```python
import pandas as pd


def test_dashboard_summary_accepts_reconstructed_day_without_store_rows():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    workbook.store = pd.DataFrame()

    summary = build_dashboard_summary(workbook)

    assert summary.store_orders == 0
    assert summary.store_amount == 0
    assert not any("便利店缺少实付金额" in warning for warning in summary.warnings)
```

- [ ] **Step 2: Run the empty-store test and verify RED**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_analytics.py::test_dashboard_summary_accepts_reconstructed_day_without_store_rows -q
```

Expected: FAIL at `analytics.py:132` with `KeyError: "['实付金额'] not in index"`.

- [ ] **Step 3: Write the failing non-empty missing-amount test**

Add:

```python
def test_dashboard_summary_warns_when_nonempty_store_lacks_paid_amount():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    workbook.store = workbook.store.drop(columns=["实付金额"])

    summary = build_dashboard_summary(workbook)

    assert summary.store_orders == 2
    assert summary.store_amount == 0
    assert any(
        "便利店缺少实付金额列，金额按 0 统计，未使用应付金额推断" in warning
        for warning in summary.warnings
    )
```

- [ ] **Step 4: Run the second test and verify RED**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_analytics.py::test_dashboard_summary_warns_when_nonempty_store_lacks_paid_amount -q
```

Expected: FAIL with the same missing-column `KeyError`.

- [ ] **Step 5: Implement a stable payment-summary helper**

Add above `build_dashboard_summary()`:

```python
def _payment_rows(frame: pd.DataFrame, label: str, warnings: list[str]) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(
            {
                "payment": pd.Series(dtype=str),
                "实付金额": pd.Series(dtype=float),
            }
        )

    if "__payment" in frame.columns:
        payment = frame["__payment"]
    else:
        payment = pd.Series("未标记", index=frame.index, dtype=str)

    if "实付金额" in frame.columns:
        paid = frame["实付金额"]
    else:
        paid = pd.Series(0.0, index=frame.index, dtype=float)
        warnings.append(f"{label}缺少实付金额列，金额按 0 统计，未使用应付金额推断。")

    return pd.DataFrame({"payment": payment, "实付金额": paid}, index=frame.index)
```

Replace the direct three-frame column selections with:

```python
payment_frame = pd.concat(
    [
        _payment_rows(fuel, "油品", warnings),
        _payment_rows(recharge, "加油卡充值", warnings),
        _payment_rows(store, "便利店", warnings),
    ],
    ignore_index=True,
)
```

- [ ] **Step 6: Run focused analytics tests and verify GREEN**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_analytics.py -q
```

Expected: all tests PASS; the existing fixture retains its current monetary totals.

### Task 2: Reproduce and prevent the multi-day API failure

**Files:**
- Modify: `tests/test_api.py`
- Verify: `src/petrol_station_app/analytics.py`

- [ ] **Step 1: Write a two-day workbook helper and API regression**

Add a test-local helper that creates two fuel and recharge business days but only one store day:

```python
def test_order_import_handles_business_day_without_store_orders():
    import io
    from uuid import uuid4

    import pandas as pd

    fuel = pd.DataFrame(
        [
            {
                "订单号": "F-D1",
                "支付时间": "2026-07-01 10:00:00",
                "支付方式": "微信",
                "应付金额": 100.0,
                "实付金额": 100.0,
                "订单状态": "已支付",
                "枪号": 1,
                "油号": "92#",
                "油量(升)": 10.0,
            },
            {
                "订单号": "F-D2",
                "支付时间": "2026-07-02 10:00:00",
                "支付方式": "微信",
                "应付金额": 200.0,
                "实付金额": 200.0,
                "订单状态": "已支付",
                "枪号": 1,
                "油号": "92#",
                "油量(升)": 20.0,
            },
        ]
    )
    recharge = pd.DataFrame(
        [
            {
                "订单号": "R-D1",
                "支付时间": "2026-07-01 10:00:00",
                "支付方式": "微信",
                "应付金额": 50.0,
                "实付金额": 50.0,
            },
            {
                "订单号": "R-D2",
                "支付时间": "2026-07-02 10:00:00",
                "支付方式": "微信",
                "应付金额": 60.0,
                "实付金额": 60.0,
            },
        ]
    )
    store = pd.DataFrame(
        [
            {
                "订单号": "S-D1",
                "支付时间": "2026-07-01 10:00:00",
                "支付方式": "现金",
                "商品名称": "纸抽",
                "数量": 1,
                "实付金额": 10.0,
            }
        ]
    )
    content = io.BytesIO()
    with pd.ExcelWriter(content, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)
        store.to_excel(writer, sheet_name="便利店", index=False)

    response = client.post(
        "/api/orders/import",
        data={"station": f"空便利店测试站-{uuid4().hex[:8]}"},
        files=[
            (
                "files",
                (
                    "two-days.xlsx",
                    content.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            )
        ],
    )

    assert response.status_code == 200
    by_date = {item["business_date"]: item["summary"] for item in response.json()["business_days"]}
    assert set(by_date) == {"2026-07-01", "2026-07-02"}
    assert by_date["2026-07-02"]["store_orders"] == 0
    assert by_date["2026-07-02"]["store_amount"] == 0
```

- [ ] **Step 2: Prove the regression test detects the original bug**

Temporarily restore the old direct selection in the working copy:

```python
store[["__payment", "实付金额"]].rename(columns={"__payment": "payment"})
```

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_api.py::test_order_import_handles_business_day_without_store_orders -q
```

Expected: FAIL with HTTP 500 and the line-132 missing-column traceback.

Immediately restore `_payment_rows(store, "便利店", warnings)`.

- [ ] **Step 3: Run the API regression and verify GREEN**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_api.py::test_order_import_handles_business_day_without_store_orders -q
```

Expected: PASS with HTTP 200 and zero store totals for `2026-07-02`.

### Task 3: Add privacy-safe diagnostics and build identity

**Files:**
- Create: `src/petrol_station_app/build_info.py`
- Create: `src/petrol_station_app/diagnostics.py`
- Create: `tests/test_diagnostics.py`
- Modify: `src/petrol_station_app/app.py:1-25,105-125,311-335`
- Modify: `desktop_launcher.py:13-45`
- Modify: `tests/test_api.py:10-18`

- [ ] **Step 1: Write failing build-identity tests**

Extend the health test:

```python
from petrol_station_app.build_info import BUILD_ID


def test_health_endpoint_reports_local_status():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "local-running"
    assert response.json()["build_id"] == BUILD_ID
    assert BUILD_ID == "win7-x86-20260724-uploadfix1"
```

Add a packaging assertion to `tests/test_packaging.py`:

```python
def test_desktop_launcher_logs_build_identity():
    root = Path(__file__).resolve().parents[1]
    launcher = (root / "desktop_launcher.py").read_text(encoding="utf-8")

    assert "BUILD_ID" in launcher
    assert "flush=True" in launcher
```

- [ ] **Step 2: Run build-identity tests and verify RED**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_api.py::test_health_endpoint_reports_local_status tests/test_packaging.py::test_desktop_launcher_logs_build_identity -q
```

Expected: collection/import failure because `petrol_station_app.build_info` does not exist.

- [ ] **Step 3: Implement the build identifier**

Create `src/petrol_station_app/build_info.py`:

```python
BUILD_ID = "win7-x86-20260724-uploadfix1"
```

Import `BUILD_ID` in `app.py` and return:

```python
return {
    "status": "local-running",
    "mode": "windows-local",
    "service": "petrol-station-app",
    "build_id": BUILD_ID,
}
```

After `configure_windowed_logging()` in `desktop_launcher.py`, add:

```python
from petrol_station_app.build_info import BUILD_ID

print(f"BUILD_ID={BUILD_ID}", file=sys.stderr, flush=True)
```

- [ ] **Step 4: Run build-identity tests and verify GREEN**

Run the Step 2 command again.

Expected: both tests PASS.

- [ ] **Step 5: Write the failing diagnostic privacy test**

Create `tests/test_diagnostics.py`:

```python
import logging

import pandas as pd

from petrol_station_app.diagnostics import log_order_import_diagnostics
from petrol_station_app.models import OrderWorkbook


def test_order_import_diagnostic_is_comparable_and_excludes_row_values(caplog):
    workbook = OrderWorkbook(
        path="sensitive.xlsx",
        fuel=pd.DataFrame([{"订单号": "SECRET-ORDER", "实付金额": 123.45}]),
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        log_order_import_diagnostics(
            file_hash="abc123",
            byte_count=456,
            suffix=".xlsx",
            station_name="测试站",
            boundary="08:00",
            business_workbooks={"2026-07-01": workbook},
        )

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "ORDER_IMPORT_DIAGNOSTIC " in text
    assert '"file_hash": "abc123"' in text
    assert '"byte_count": 456' in text
    assert '"business_day_boundary": "08:00"' in text
    assert "\\\\u8ba2\\\\u5355\\\\u53f7" in text
    assert "SECRET-ORDER" not in text
    assert "123.45" not in text
```

- [ ] **Step 6: Run the diagnostic test and verify RED**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_diagnostics.py -q
```

Expected: collection failure because `petrol_station_app.diagnostics` does not exist.

- [ ] **Step 7: Implement privacy-safe diagnostic logging**

Create `src/petrol_station_app/diagnostics.py`:

```python
from __future__ import annotations

import json
import locale
import logging
import platform

from .build_info import BUILD_ID
from .models import OrderWorkbook


def _escaped_columns(workbook: OrderWorkbook) -> dict[str, list[str]]:
    return {
        "fuel": [str(item).encode("unicode_escape").decode("ascii") for item in workbook.fuel.columns],
        "recharge": [str(item).encode("unicode_escape").decode("ascii") for item in workbook.recharge.columns],
        "store": [str(item).encode("unicode_escape").decode("ascii") for item in workbook.store.columns],
    }


def log_order_import_diagnostics(
    *,
    file_hash: str,
    byte_count: int,
    suffix: str,
    station_name: str,
    boundary: str,
    business_workbooks: dict[str, OrderWorkbook],
) -> None:
    days = {}
    for business_date, workbook in sorted(business_workbooks.items()):
        days[business_date] = {
            "rows": {
                "fuel": int(len(workbook.fuel)),
                "recharge": int(len(workbook.recharge)),
                "store": int(len(workbook.store)),
            },
            "columns": _escaped_columns(workbook),
        }
    payload = {
        "build_id": BUILD_ID,
        "file_hash": file_hash,
        "byte_count": int(byte_count),
        "suffix": suffix.lower(),
        "station_name": station_name,
        "business_day_boundary": boundary,
        "platform": platform.platform(),
        "locale": list(locale.getlocale()),
        "preferred_encoding": locale.getpreferredencoding(False),
        "days": days,
    }
    logging.getLogger("uvicorn.error").info(
        "ORDER_IMPORT_DIAGNOSTIC %s",
        json.dumps(payload, ensure_ascii=True, sort_keys=True),
    )
```

- [ ] **Step 8: Call diagnostics after business-day splitting**

In `import_order_files()`, retain the boundary once and call diagnostics before persistence:

```python
boundary = station_settings()["business_day_boundary"]
split = split_order_workbook(workbook, boundary)
log_order_import_diagnostics(
    file_hash=file_hash,
    byte_count=len(file_bytes),
    suffix=suffix,
    station_name=station_name,
    boundary=boundary,
    business_workbooks=split,
)
```

Import `log_order_import_diagnostics` from `.diagnostics`.

- [ ] **Step 9: Run diagnostic and API tests**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_diagnostics.py tests/test_api.py::test_health_endpoint_reports_local_status tests/test_api.py::test_order_import_handles_business_day_without_store_orders -q
```

Expected: all tests PASS and no sensitive row values appear in captured logs.

### Task 4: Regression, documentation, build, and artifact verification

**Files:**
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`
- Generate: `deliverable/PetrolStationApp-Win7-x86.exe`

- [ ] **Step 1: Run Python 3.8 syntax verification**

Run on Windows through the existing build script preflight or directly:

```powershell
C:\Python38-32\python.exe -m compileall -q desktop_launcher.py build_exe.py build_win7_x86.py src
```

Expected: exit code 0 with no syntax errors.

- [ ] **Step 2: Run focused feature tests**

Run:

```bash
PYTHONPATH=src .venv-check/bin/python -m pytest tests/test_analytics.py tests/test_diagnostics.py tests/test_api.py::test_health_endpoint_reports_local_status tests/test_api.py::test_order_import_handles_business_day_without_store_orders tests/test_packaging.py::test_desktop_launcher_logs_build_identity -q
```

Expected: all selected tests PASS.

- [ ] **Step 3: Run the full Linux regression suite**

Run:

```bash
.venv-check/bin/python -m pytest -q
```

Expected: no new failures. The four pre-existing Linux-only packaging failures may remain because the Linux environment has no Windows `sqlite3/OpenSSL/libffi` DLLs; list them explicitly rather than reporting a fully green suite.

- [ ] **Step 4: Update tester documentation**

Add to `deliverable/Windows7使用说明.txt`:

```text
问题反馈
打开 http://127.0.0.1:8765/api/health，记录 build_id。
上传失败时，请同时提供 runtime\desktop.log 中的 BUILD_ID 和 ORDER_IMPORT_DIAGNOSTIC 行。
诊断行只包含文件哈希、系统环境、业务日行数和列名，不包含订单内容。
```

Add a new candidate section to the compatibility record containing:

- build ID `win7-x86-20260724-uploadfix1`
- new EXE SHA-256
- Windows host three-format upload results
- Win7 x64 original-file result
- Win7 x86 result

Leave both Win7 results as `待测试` until the user reports them.

- [ ] **Step 5: Rebuild with the pinned Windows x86 toolchain**

Run:

```powershell
$env:PYTHON38_X86 = 'C:\Python38-32\python.exe'
$env:UCRT_X86_DIR = 'C:\Program Files (x86)\Windows Kits\10\Redist\10.0.19041.0\ucrt\DLLs\x86'
$env:HTTP_PROXY = 'http://127.0.0.1:7897'
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\build_win7_x86.ps1
```

Expected: exit code 0 and `deliverable/PetrolStationApp-Win7-x86.exe` rebuilt.

- [ ] **Step 6: Verify PE architecture and hash**

Run:

```bash
file deliverable/PetrolStationApp-Win7-x86.exe
sha256sum deliverable/PetrolStationApp-Win7-x86.exe
objdump -f deliverable/PetrolStationApp-Win7-x86.exe
```

Expected:

- `PE32 executable (GUI) Intel 80386`
- `file format pei-i386`
- one recorded SHA-256 value copied into the compatibility record

- [ ] **Step 7: Perform Windows packaged upload smoke tests**

Start the EXE on an isolated port and assert:

1. `/api/health` returns HTTP 200 and `build_id=win7-x86-20260724-uploadfix1`.
2. Existing order fixture XLSX returns HTTP 200.
3. Generated two-day XLSX with one empty store day returns HTTP 200.
4. Shift-report XLSX returns HTTP 200.
5. Customer-reference XLS returns HTTP 200.

Stop only the PIDs that own the isolated test port.

- [ ] **Step 8: Copy the candidate to a new Windows Desktop folder**

Create:

```text
Desktop\PetrolStation-Windows7-uploadfix1-20260724
```

Copy:

- `PetrolStationApp-Win7-x86.exe`
- `Windows7使用说明.txt`
- `Windows7兼容性测试记录-2026-07-23.md`

Do not overwrite the previous Desktop candidate folder.

- [ ] **Step 9: Win7 VM acceptance handoff**

On Win7 x64:

1. End all old `PetrolStationApp*.exe` processes.
2. Verify no `LISTENING` entry remains on port 8765.
3. Verify the new EXE SHA-256.
4. Start the new package and confirm `/api/health` build ID.
5. Upload the original failing file.
6. Record HTTP result plus `BUILD_ID` and `ORDER_IMPORT_DIAGNOSTIC` lines.

Repeat on Win7 x86. Do not mark the compatibility record PASS until both systems complete this sequence.
