# Duplicate Shift Workflow Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an already-imported shift report advance the user to its existing business day without writing it again.

**Architecture:** Preserve duplicate file classification data in the preview manifest, expose duplicate dates from the API, and use the current dashboard reload path in the browser only when the selected upload consists solely of same-mode duplicate files.

**Tech Stack:** FastAPI, pandas/openpyxl, vanilla JavaScript, pytest, Node test runner.

---

### Task 1: Preserve duplicate shift dates in the preview

**Files:**
- Modify: `tests/test_smart_import.py`
- Modify: `src/petrol_station_app/smart_import.py`
- Modify: `src/petrol_station_app/app.py`

- [ ] Add a test that imports a shift report for a unique station, previews the identical bytes again, and expects `kind == "duplicate"`, `status == "skipped"`, and `business_dates == ["2026-06-25"]`.
- [ ] Run that focused test and verify it fails because duplicates currently receive `business_dates: []`.
- [ ] Classify duplicate staged files read-only, preserve their business dates, and expose `duplicate_shift_business_dates` from `/api/smart-import/preview`.
- [ ] Re-run the focused test and the smart-import suite.

### Task 2: Recover the workflow for duplicate-only shift uploads

**Files:**
- Modify: `tests/test_smart_import_ui.mjs`
- Modify: `src/petrol_station_app/static/app.js`

- [ ] Add a Node test for a helper that recognizes one or more same-mode duplicate dates as a recoverable already-imported upload.
- [ ] Run it and verify it fails before the helper exists.
- [ ] Add the minimal branch after preview: show an explanatory toast, cancel/close the preview, reload the latest duplicate date, and leave workflow-step derivation to `loadDashboardDay`.
- [ ] Re-run Node tests and static UI tests.

### Task 3: Verify end to end

- [ ] Run focused Python and Node suites.
- [ ] Use an isolated runtime containing a shift and order for the same date; preview the same shift a second time and verify the dialog closes and the page displays step 3 or the appropriate confirmed state.
