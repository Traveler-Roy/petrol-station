# Import Confirmation and Dashboard Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate the Windows first-import false failure, expose an unmistakable shift-confirmation step, and remove the clipped internal scrollbar from completed dashboard rankings.

**Architecture:** Explicitly close every `pandas.ExcelFile`, then treat preview-directory deletion as best-effort cleanup after durable imports. Keep workflow state derived from backend data, but close every successful import dialog, navigate to the latest imported day, clarify confirmation copy, and render only five ranking rows with a full-detail drawer entry.

**Tech Stack:** Python 3.8, FastAPI, pandas/openpyxl, SQLite, vanilla JavaScript/CSS, Node test runner, pytest, PyInstaller 5.13.2 x86.

**Workspace note:** `/home/roy/petrol-station` is not a Git repository. Commit steps are replaced with explicit verification checkpoints; no source-history operation is possible.

---

### Task 1: Close Excel Handles Deterministically

**Files:**
- Modify: `src/petrol_station_app/parser.py`
- Modify: `src/petrol_station_app/shift_report_parser.py`
- Modify: `tests/test_parser.py`
- Modify: `tests/test_shift_report_parser.py`

- [ ] **Step 1: Write failing order-parser handle tests**

Add tracking around the real `pandas.ExcelFile` constructor:

```python
def test_order_validation_closes_excel_file(monkeypatch):
    import petrol_station_app.parser as parser

    real_excel_file = parser.pd.ExcelFile
    opened = []

    class TrackingExcelFile:
        def __init__(self, *args, **kwargs):
            self.inner = real_excel_file(*args, **kwargs)
            self.closed = False
            opened.append(self)

        @property
        def sheet_names(self):
            return self.inner.sheet_names

        def close(self):
            self.inner.close()
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            self.close()

    monkeypatch.setattr(parser.pd, "ExcelFile", TrackingExcelFile)

    assert parser.validate_order_workbook(FIXTURES / "order_details.xlsx").ok
    assert opened
    assert all(item.closed for item in opened)
```

Add the same assertion for `load_order_workbook`.

- [ ] **Step 2: Write the failing shift sheet-name handle test**

In `tests/test_shift_report_parser.py`, wrap the real `pd.ExcelFile`, call
`validate_shift_report`, and assert every created wrapper has `closed is True`.

- [ ] **Step 3: Run the focused tests and verify RED**

Run:

```bash
.venv-check/bin/python -m pytest \
  tests/test_parser.py::test_order_validation_closes_excel_file \
  tests/test_parser.py::test_order_loading_closes_excel_files \
  tests/test_shift_report_parser.py::test_shift_validation_closes_excel_file -q
```

Expected: FAIL because the current code reads `.sheet_names` without entering or closing the Excel file.

- [ ] **Step 4: Implement scoped sheet-name readers**

Replace the order parser helper with:

```python
def _sheet_names(path: Path) -> list[str]:
    if not path.exists():
        raise FileNotFoundError(path)
    with pd.ExcelFile(path) as excel_file:
        return [str(name) for name in excel_file.sheet_names]
```

Change `_normalized_sheet_name_map` to accept `list[str]`, and make
`validate_order_workbook` and `load_order_workbook` work only with the copied
name list.

In `shift_report_parser.py`, change `_sheet_names` to:

```python
def _sheet_names(path: Path) -> list[str]:
    try:
        with pd.ExcelFile(path) as excel_file:
            return [str(name).strip() for name in excel_file.sheet_names]
    except Exception as exc:
        raise ValueError(f"无法读取 Excel 文件：{exc}") from exc
```

- [ ] **Step 5: Run parser regression tests and verify GREEN**

Run:

```bash
.venv-check/bin/python -m pytest \
  tests/test_parser.py tests/test_shift_report_parser.py -q
```

Expected: all pass.

- [ ] **Step 6: Record checkpoint**

Inspect the changed functions and confirm no `pd.ExcelFile(path).sheet_names`
expression remains:

```bash
rg -n "ExcelFile" src/petrol_station_app/parser.py src/petrol_station_app/shift_report_parser.py
```

Expected: every construction appears inside a `with` statement.

---

### Task 2: Prevent Cleanup Locks from Turning Successful Imports into HTTP 500

**Files:**
- Modify: `src/petrol_station_app/smart_import.py`
- Modify: `src/petrol_station_app/app.py`
- Modify: `tests/test_smart_import.py`

- [ ] **Step 1: Write a failing commit-cleanup test**

Add:

```python
def test_successful_commit_survives_locked_preview_cleanup(monkeypatch):
    import petrol_station_app.app as app_module

    station = f"清理锁-{uuid4().hex}"
    preview = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[(
            "files",
            ("订单.xlsx", _order_bytes("2026-07-30"),
             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        )],
    ).json()
    item = preview["files"][0]

    def locked(_preview_id):
        raise PermissionError(32, "另一个程序正在使用此文件")

    monkeypatch.setattr(app_module, "remove_preview", locked)
    response = client.post(
        "/api/smart-import/commit",
        json={
            "preview_id": preview["preview_id"],
            "selections": [{"file_id": item["id"], "selected": True}],
        },
    )

    assert response.status_code == 200
    assert response.json()["imported_count"] == 1
    assert upload_record_for_date("2026-07-30", station_name=station) is not None
```

- [ ] **Step 2: Write a failing stale-cleanup isolation test**

Create two expired UUID preview directories, monkeypatch `shutil.rmtree` to
raise `PermissionError` for one directory only, call `cleanup_previews`, and
assert the other expired directory is removed without an exception escaping.

- [ ] **Step 3: Run the tests and verify RED**

Run:

```bash
.venv-check/bin/python -m pytest \
  tests/test_smart_import.py::test_successful_commit_survives_locked_preview_cleanup \
  tests/test_smart_import.py::test_locked_expired_preview_does_not_block_other_cleanup -q
```

Expected: both FAIL with `PermissionError`.

- [ ] **Step 4: Make stale cleanup per-directory best effort**

In `cleanup_previews`:

```python
        if created < cutoff:
            safe = _safe_preview_dir(candidate.name)
            try:
                shutil.rmtree(safe)
            except PermissionError:
                continue
```

Do not catch path-validation errors or manifest parsing failures beyond the
existing behavior.

- [ ] **Step 5: Make post-commit cleanup non-authoritative**

In `smart_import_commit`, calculate `imported_count` before cleanup, then:

```python
    try:
        remove_preview(request.preview_id)
    except PermissionError as exc:
        log_operation(
            "smart_import_preview_cleanup_deferred",
            f"导入已完成，临时预览文件稍后清理：{exc}",
            "warn",
        )
```

Only suppress `PermissionError`; other programming and path errors still
surface.

- [ ] **Step 6: Run smart-import regression tests and verify GREEN**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_smart_import.py -q
```

Expected: all pass and the locked-cleanup response is HTTP 200.

---

### Task 3: Close Every Successful Import Dialog and Navigate to the Latest Day

**Files:**
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `tests/test_smart_import_ui.mjs`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing frontend source-behavior tests**

Replace the order-only expectations with:

```python
commit_js = js.split(
    "async function commitSmartImportPreview", 1
)[1].split("// 保留旧函数名", 1)[0]
assert "let smartImportCommittedSuccessfully = false;" in commit_js
assert "smartImportCommittedSuccessfully = Number(payload.imported_count || 0) > 0;" in commit_js
assert "if (smartImportCommittedSuccessfully) closeSmartImportAfterSuccessfulImport();" in commit_js
assert "smartImportOrderCommitted" not in commit_js
```

In the Node test, assert latest-date selection:

```javascript
assert.match(refreshBody, /successfulDates\[successfulDates\.length - 1\]/);
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
node --test tests/test_smart_import_ui.mjs
.venv-check/bin/python -m pytest \
  tests/test_static_ui.py::test_successful_smart_import_closes_the_dialog \
  tests/test_static_ui.py::test_smart_import_refresh_selects_latest_imported_day -q
```

Expected: FAIL because the current dialog only closes for order imports and
chooses index `0`.

- [ ] **Step 3: Generalize the close helper**

Rename `closeSmartImportAfterOrderImport` to:

```javascript
function closeSmartImportAfterSuccessfulImport() {
  window.setTimeout(function closeAfterSuccess() {
    closeSmartImportDialog();
    var primary = document.querySelector(
      "#workflow-current-task button.primary-button, " +
      "#workflow-current-task button.secondary-button"
    );
    if (primary) primary.focus();
  }, 250);
}
```

- [ ] **Step 4: Select the latest successful business date**

Change:

```javascript
async function refreshSmartImportAfterCommit(successfulDates) {
  try {
    if (successfulDates.length) {
      await loadDashboardDays();
      activeBusinessDate = successfulDates[successfulDates.length - 1];
      await loadDashboardDay(activeBusinessDate);
    }
```

Backend dates are sorted, so the final value is the newest imported business
day.

- [ ] **Step 5: Close after any real success**

Inside `commitSmartImportPreview`:

```javascript
let smartImportCommittedSuccessfully = false;
// ...
smartImportCommittedSuccessfully = Number(payload.imported_count || 0) > 0;
// ...
if (smartImportCommittedSuccessfully) {
  closeSmartImportAfterSuccessfulImport();
}
```

Keep the dialog open when every file is skipped or the request throws.

- [ ] **Step 6: Run frontend import tests and verify GREEN**

Run:

```bash
node --test tests/test_smart_import_ui.mjs
.venv-check/bin/python -m pytest tests/test_static_ui.py -q
```

Expected: all pass.

---

### Task 4: Make Shift Confirmation Unmistakable

**Files:**
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing copy and status tests**

Add:

```python
def test_workflow_names_shift_confirmation_explicitly():
    js = APP_JS.read_text(encoding="utf-8")
    assert '"确认班报与订单核对结果"' in js
    assert '"确认班报核对结果"' in js
    assert '"确认后，该业务日将标记为已确认，随后即可生成正式报表。"' in js


def test_completed_dashboard_shows_shift_confirmation_status():
    html = INDEX_HTML.read_text(encoding="utf-8")
    js = APP_JS.read_text(encoding="utf-8")
    assert 'id="completed-confirmation-status"' in html
    assert "班报核对已确认" in js
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
.venv-check/bin/python -m pytest \
  tests/test_static_ui.py::test_workflow_names_shift_confirmation_explicitly \
  tests/test_static_ui.py::test_completed_dashboard_shows_shift_confirmation_status -q
```

Expected: FAIL on old copy and missing status element.

- [ ] **Step 3: Update the fourth-step task**

Render:

```javascript
target.replaceChildren(
  headingBlock(
    "确认班报与订单核对结果",
    "确认后，该业务日将标记为已确认，随后即可生成正式报表。",
  ),
  recap,
  workflowButton("workflow-confirm-result", "确认班报核对结果"),
);
```

- [ ] **Step 4: Add completed confirmation status**

Add a compact status beside the completed date/report band:

```html
<span id="completed-confirmation-status" class="completed-confirmation-status">
  班报核对已确认
</span>
```

Set its text during `renderCompletedDashboard`, and style it as a green
outlined badge that does not compete with report downloads.

- [ ] **Step 5: Run workflow/static tests and verify GREEN**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py -q
node --test tests/test_workflow_state_ui.mjs -q
```

Expected: all pass.

---

### Task 5: Remove the Completed-Ranking Scroll Trap

**Files:**
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`
- Modify: `tests/test_static_ui.py`

- [ ] **Step 1: Write failing ranking tests**

Add:

```python
def test_completed_rankings_show_five_rows_and_a_full_detail_action():
    js = APP_JS.read_text(encoding="utf-8")
    assert "const visibleRows = rows.slice(0, maxRows);" in js
    assert 'data-chart-detail="${type}"' in js
    assert "查看全部" in js


def test_completed_rankings_do_not_have_an_internal_scrollbar():
    css = STYLES.read_text(encoding="utf-8")
    block = css.split(".completed-chart-layout .rank-list", 1)[1].split("}", 1)[0]
    assert "overflow-y" not in block
    assert "max-height" not in block
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
.venv-check/bin/python -m pytest \
  tests/test_static_ui.py::test_completed_rankings_show_five_rows_and_a_full_detail_action \
  tests/test_static_ui.py::test_completed_rankings_do_not_have_an_internal_scrollbar -q
```

Expected: FAIL because eight rows are rendered and CSS forces a 280px scroll
area.

- [ ] **Step 3: Preserve the full total while limiting visible rows**

Change `renderLegend` to accept `maxRows = 8`:

```javascript
function renderLegend(targetId, rows, valueKey, maxRows = 8) {
  const target = el(targetId);
  if (!target) return;
  const type = chartTypeFromTarget(targetId);
  const total = (rows || []).reduce(
    (sum, row) => sum + Number(row[valueKey] || 0),
    0,
  );
  const visibleRows = rows.slice(0, maxRows);
  // existing row rendering uses visibleRows
  if (rows.length > maxRows) {
    target.insertAdjacentHTML(
      "beforeend",
      `<button class="ranking-view-all text-button" type="button"
        data-chart-detail="${type}">查看全部 ${rows.length} 项</button>`,
    );
  }
}
```

Call `renderLegend(legendId, rows, valueKey, 5)` from
`renderCompletedDonut`. Keep legacy dashboard legends at their existing
default.

- [ ] **Step 4: Remove completed-card internal scrolling**

Replace:

```css
.completed-chart-layout .rank-list {
  max-height: 280px;
  overflow-y: auto;
}
```

with:

```css
.completed-chart-layout .rank-list {
  align-self: start;
}

.ranking-view-all {
  width: 100%;
  justify-content: center;
  margin-top: 4px;
}
```

- [ ] **Step 5: Run static tests and verify GREEN**

Run:

```bash
.venv-check/bin/python -m pytest tests/test_static_ui.py -q
node --check src/petrol_station_app/static/app.js
```

Expected: all pass.

---

### Task 6: Browser-Reproduce the Reported Win11 Data State

**Files:**
- Read: `/mnt/c/Users/Roy/Desktop/PetrolStationApp/runtime/data/petrol_station.db`
- Create temporary copy under: `/tmp/petrol-import-flow-qa/`
- Capture temporary screenshots under: `/tmp/petrol-import-flow-qa/screenshots/`

- [ ] **Step 1: Copy user state to an isolated QA directory**

Copy the database and required uploaded files into a temporary application
root. Never point the source server at the live Desktop database.

- [ ] **Step 2: Start the source app with isolated environment variables**

Run:

```bash
env PETROL_STATION_HOME=/tmp/petrol-import-flow-qa \
    PETROL_STATION_PORT=8878 \
    .venv-check/bin/python run_server.py
```

- [ ] **Step 3: Capture and inspect an open business day**

Select an open day with order and shift data (for example 2026-06-29). Verify:

- step 3 or 4 is visible;
- “确认班报核对结果” is visible after reconciliation;
- the import dialog is not blocking the current task.

- [ ] **Step 4: Capture and inspect completed 2026-06-26**

Verify:

- completed dashboard is shown;
- “班报核对已确认” is visible;
- payment ranking shows at most five full rows;
- there is no inner scrollbar or clipped row;
- “查看全部” opens the existing detail drawer.

- [ ] **Step 5: Check responsive layouts and browser errors**

Capture 1366×768 and the screenshot-equivalent wide viewport. Confirm no
document-level horizontal overflow, no clipped primary controls, and no
console/runtime errors.

- [ ] **Step 6: Stop the isolated server/browser**

End only the processes started for this QA run.

---

### Task 7: Update Identity, Verify, Package, and Replace the Shared EXE

**Files:**
- Modify: `src/petrol_station_app/build_info.py`
- Modify: `tests/test_api.py`
- Modify: `tests/test_packaging.py`
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `deliverable/Windows7使用说明.txt`
- Modify: `docs/Windows7兼容性测试记录-2026-07-23.md`
- Output: `deliverable/PetrolStationApp-Win7-x86.exe`
- Output: `/mnt/c/Users/Roy/Desktop/ps-win7/PetrolStationApp-Win7-x86.exe`

- [ ] **Step 1: Write and verify the failing build-ID expectation**

Set test expectations to:

```python
assert BUILD_ID == "win7-x86-20260728-import-flow-fix1"
```

Run the health test and verify it fails against the previous build ID.

- [ ] **Step 2: Update build ID and cache keys**

Set:

```python
BUILD_ID = "win7-x86-20260728-import-flow-fix1"
```

Use `20260728-import-flow-fix1` for `styles.css`, `workflow-state.js`, and
`app.js` query strings.

- [ ] **Step 3: Run pre-build verification**

Run:

```bash
.venv-check/bin/python -m pytest -q
node --test tests/test_workflow_state_ui.mjs tests/test_smart_import_ui.mjs
node --check src/petrol_station_app/static/workflow-state.js
node --check src/petrol_station_app/static/app.js
/mnt/c/Python38-32/python.exe -m compileall -q \
  src desktop_launcher.py build_exe.py build_win7_x86.py
```

Expected: all pass.

- [ ] **Step 4: Build with the existing x86 chain**

Run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command \
  '$env:PYTHON38_X86="C:\Python38-32\python.exe";
   $env:UCRT_X86_DIR="C:\Program Files (x86)\Windows Kits\10\Redist\10.0.19041.0\ucrt\DLLs\x86";
   & "\\wsl.localhost\Ubuntu-24.04\home\roy\petrol-station\tools\build_win7_x86.ps1";
   exit $LASTEXITCODE'
```

- [ ] **Step 5: Validate and smoke-test the EXE**

Run `file`, `objdump -f`, and `sha256sum`; expect PE32/i386. Start the EXE
with an isolated Windows data directory and port, then verify `/api/health`
returns `win7-x86-20260728-import-flow-fix1`.

- [ ] **Step 6: Update delivery documents**

Document:

- the Win11 `PermissionError` root cause;
- explicit Excel-handle closure;
- non-authoritative preview cleanup;
- new confirmation wording;
- completed-ranking behavior;
- full test result, build size, hash, and smoke-test result.

- [ ] **Step 7: Replace the fixed shared deliverable safely**

Confirm no same-name process is running, record the existing hash, copy the
previous EXE to `/tmp/PetrolStationApp-Win7-x86-pre-import-flow-fix1.exe`,
then overwrite the fixed shared path without creating a new folder.

- [ ] **Step 8: Verify byte identity**

Run:

```bash
sha256sum \
  deliverable/PetrolStationApp-Win7-x86.exe \
  /mnt/c/Users/Roy/Desktop/ps-win7/PetrolStationApp-Win7-x86.exe
```

Expected: identical hashes and PE32/i386 for both paths.

---

## Plan Self-Review

### Spec coverage

- Win11 file-lock root cause and false HTTP failure: Tasks 1 and 2.
- Automatic close for order and shift success: Task 3.
- Latest imported business-day navigation: Task 3.
- Explicit shift-confirmation language and completed status: Task 4.
- Five-row ranking, full-detail action, no internal scrollbar: Task 5.
- User-state browser reproduction without touching live data: Task 6.
- Win7 x86 compatibility, build identity, packaging, fixed shared path: Task 7.

### Placeholder scan

The plan contains no TBD/TODO/“implement later” items. Every code change has a
specific target, test, command, and expected result.

### Type and naming consistency

- `closeSmartImportAfterSuccessfulImport` is introduced and used consistently.
- `smartImportCommittedSuccessfully` replaces the order-only flag consistently.
- `renderLegend(..., maxRows = 8)` keeps existing callers compatible and the
  completed dashboard explicitly passes `5`.
- BUILD_ID and asset cache key use the same `import-flow-fix1` suffix.

