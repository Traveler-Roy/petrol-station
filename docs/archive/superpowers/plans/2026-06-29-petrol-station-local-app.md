# Petrol Station Local App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Windows-local web app that turns a gas station system order export plus staff shift inputs into a dashboard and three Excel reports.

**Architecture:** FastAPI serves a static HTML/CSS/JS frontend and JSON APIs. Python modules own Excel parsing, aggregation, staff input validation, dashboard metrics, and report generation. Generated reports and uploaded files are stored under workspace-local `runtime/`.

**Tech Stack:** Python 3.11 conda env, FastAPI, Uvicorn, pandas, openpyxl, xlrd, pytest, httpx, python-multipart, vanilla HTML/CSS/JS.

---

## File Structure

- `environment.yml`: conda environment definition for Windows setup.
- `requirements.txt`: pip dependencies installed inside the conda environment.
- `start-app.bat`: double-click Windows launcher for the local web app.
- `src/petrol_station_app/__init__.py`: package marker.
- `src/petrol_station_app/models.py`: dataclasses and typed dictionaries for summaries and validation results.
- `src/petrol_station_app/parser.py`: order-detail Excel validation and parsing.
- `src/petrol_station_app/analytics.py`: oil, payment, recharge, convenience store, KPI, and dashboard aggregation.
- `src/petrol_station_app/shift.py`: staff-entered shift data defaults and calculations.
- `src/petrol_station_app/reports.py`: generates sales daily, payment detail, and shift handover `.xlsx` files.
- `src/petrol_station_app/storage.py`: workspace runtime directories and saved artifact paths.
- `src/petrol_station_app/app.py`: FastAPI routes and static serving.
- `src/petrol_station_app/static/index.html`: app shell and workflow UI.
- `src/petrol_station_app/static/styles.css`: dashboard design system and responsive layout.
- `src/petrol_station_app/static/app.js`: upload, validation, dashboard rendering, staff input, report generation.
- `tests/fixtures/`: copied sample input workbooks for stable tests.
- `tests/test_parser.py`: parser and wrong-file tests.
- `tests/test_analytics.py`: dashboard metric tests.
- `tests/test_shift.py`: shift calculation tests.
- `tests/test_reports.py`: report generation tests.
- `tests/test_api.py`: FastAPI endpoint tests.

## Task 1: Environment And Project Skeleton

**Files:**
- Create: `environment.yml`
- Create: `requirements.txt`
- Create: `src/petrol_station_app/__init__.py`
- Create: `src/petrol_station_app/models.py`
- Create: `src/petrol_station_app/storage.py`
- Create: `tests/fixtures/README.md`

- [ ] **Step 1: Write dependency files**

Create `environment.yml` with Python 3.11 and pip. Create `requirements.txt` containing:

```text
fastapi==0.115.6
uvicorn[standard]==0.32.1
pandas==2.2.3
openpyxl==3.1.5
xlrd==2.0.1
python-multipart==0.0.20
pytest==8.3.4
httpx==0.28.1
```

- [ ] **Step 2: Create conda environment**

Run:

```powershell
& 'D:\Work\Miniconda3\Scripts\conda.exe' create -p .\.conda python=3.11 pip -y
.\.conda\python.exe -m pip install -r requirements.txt
```

Expected: conda env exists at `.conda`, pip packages install.

- [ ] **Step 3: Create package skeleton**

Create package and storage helpers. `storage.py` must expose `runtime_dir()`, `uploads_dir()`, `reports_dir()`, and `ensure_runtime_dirs()`.

- [ ] **Step 4: Run import smoke test**

Run:

```powershell
.\.conda\python.exe -c "import fastapi, pandas, openpyxl, xlrd; print('ok')"
```

Expected: `ok`.

## Task 2: Parser With Entry Validation

**Files:**
- Create: `src/petrol_station_app/parser.py`
- Create: `tests/test_parser.py`
- Copy fixture: `tests/fixtures/order_details.xlsx`

- [ ] **Step 1: Write failing tests**

Tests must assert that the sample order workbook validates, exposes sheets `油品`, `加油卡充值`, `便利店`, returns 520 fuel rows, and rejects `prd ＆information/盈曦石家庄站6月25日销售日报.xls` as a wrong upload for the order-detail entrance.

- [ ] **Step 2: Run tests and verify failure**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_parser.py -v
```

Expected: fail because `parser.py` behavior is missing.

- [ ] **Step 3: Implement parser**

Implement:

- `validate_order_workbook(path: Path) -> ValidationResult`
- `load_order_workbook(path: Path) -> OrderWorkbook`

Validation passes when the workbook contains the order-detail sheet structure or core columns. Validation fails with Chinese error messages for sales daily/payment/shift templates.

- [ ] **Step 4: Verify parser tests pass**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_parser.py -v
```

Expected: all parser tests pass.

## Task 3: Analytics And Dashboard Metrics

**Files:**
- Create: `src/petrol_station_app/analytics.py`
- Create: `tests/test_analytics.py`

- [ ] **Step 1: Write failing tests**

Tests must parse the fixture and assert:

- total fuel order count is 520.
- fuel types include `92#车用汽油`, `95#车用汽油`, `0#车用柴油`.
- dashboard has positive `total_volume_liters`, `gross_amount`, `paid_amount`, `discount_amount`.
- payment breakdown includes WeChat, Alipay, stored card, Douyin, Tuanyou, Didi, and Bank of Communications where present.
- recharge count is 79 and convenience order count is 2.

- [ ] **Step 2: Run tests and verify failure**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_analytics.py -v
```

Expected: fail because analytics functions are missing.

- [ ] **Step 3: Implement analytics**

Implement:

- `build_dashboard_summary(order_workbook: OrderWorkbook) -> DashboardSummary`
- payment normalization from raw Chinese payment names into stable display groups.
- oil type cleanup from `92#车用汽油` to `92#`, etc.
- warning generation for missing sheets, zero paid amount, negative values, or empty fuel data.

- [ ] **Step 4: Verify analytics tests pass**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_analytics.py -v
```

Expected: all analytics tests pass.

## Task 4: Staff Shift Input And Calculations

**Files:**
- Create: `src/petrol_station_app/shift.py`
- Create: `tests/test_shift.py`

- [ ] **Step 1: Write failing tests**

Tests must assert:

- default gun rows cover 1-22 sample gun numbers.
- walk amount is `end_meter - start_meter`.
- negative walk amount produces a warning.
- tank inventory difference is calculated from opening inventory, incoming liters, transfer liters, sales liters, and closing inventory.

- [ ] **Step 2: Run tests and verify failure**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_shift.py -v
```

Expected: fail because shift functions are missing.

- [ ] **Step 3: Implement shift helpers**

Implement:

- `default_shift_input() -> dict`
- `calculate_gun_rows(rows: list[dict]) -> tuple[list[dict], list[str]]`
- `calculate_tank_rows(rows: list[dict], sales_by_oil: dict[str, float]) -> tuple[list[dict], list[str]]`

- [ ] **Step 4: Verify shift tests pass**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_shift.py -v
```

Expected: all shift tests pass.

## Task 5: Report Generation

**Files:**
- Create: `src/petrol_station_app/reports.py`
- Create: `tests/test_reports.py`

- [ ] **Step 1: Write failing tests**

Tests must generate three `.xlsx` reports from the fixture and default shift input. Verify files exist and contain sheet names:

- `销售日报`
- `收款明细`
- `油交接班表`

Also verify the sales report includes `销售快报`, payment report includes `合计`, and shift report includes `交班班长`.

- [ ] **Step 2: Run tests and verify failure**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_reports.py -v
```

Expected: fail because report generation is missing.

- [ ] **Step 3: Implement report generation**

Use `openpyxl` to create readable `.xlsx` outputs with styled headers, number formats, totals, and Chinese labels. The first version may approximate the source workbook layout, but must preserve all required fields.

- [ ] **Step 4: Verify report tests pass**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_reports.py -v
```

Expected: all report tests pass.

## Task 6: FastAPI App

**Files:**
- Create: `src/petrol_station_app/app.py`
- Create: `tests/test_api.py`

- [ ] **Step 1: Write failing tests**

Tests must assert:

- `GET /api/health` returns local-system status.
- `POST /api/orders/validate` accepts the order fixture and returns dashboard metrics.
- `POST /api/orders/validate` rejects a sales daily template.
- `POST /api/reports/generate` returns links to three report files.

- [ ] **Step 2: Run tests and verify failure**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_api.py -v
```

Expected: fail because API routes are missing.

- [ ] **Step 3: Implement API routes**

Implement static serving plus JSON endpoints. Store uploads in `runtime/uploads`, reports in `runtime/reports`, and return relative download URLs.

- [ ] **Step 4: Verify API tests pass**

Run:

```powershell
.\.conda\python.exe -m pytest tests/test_api.py -v
```

Expected: all API tests pass.

## Task 7: Frontend And Launcher

**Files:**
- Create: `src/petrol_station_app/static/index.html`
- Create: `src/petrol_station_app/static/styles.css`
- Create: `src/petrol_station_app/static/app.js`
- Create: `start-app.bat`

- [ ] **Step 1: Implement frontend from concept**

Build the left nav, local status bar, workflow panels, order upload entrance, staff entry form, dashboard, exception list, and report download section. Use compact Chinese labels and clear warning states.

- [ ] **Step 2: Implement launcher**

`start-app.bat` activates `.conda`, starts `uvicorn petrol_station_app.app:app --reload --host 127.0.0.1 --port 8765`, waits briefly, and opens `http://127.0.0.1:8765`.

- [ ] **Step 3: Run full test suite**

Run:

```powershell
.\.conda\python.exe -m pytest -v
```

Expected: all tests pass.

- [ ] **Step 4: Run app smoke test**

Run:

```powershell
.\.conda\python.exe -m uvicorn petrol_station_app.app:app --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765`, upload the sample order detail file, confirm dashboard metrics render, submit shift defaults, and generate reports.
