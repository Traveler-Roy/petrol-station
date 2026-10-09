# Dashboard Persistence And Analytics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the homepage default to the latest uploaded business day, support switching historical daily results, and add seven-day moving average, member RFM, and high-value member alerts.

**Architecture:** Store dashboard summaries in SQLite alongside upload records. Expose dashboard read APIs that reconstruct analytics from archived order workbooks. Keep homepage as the daily operating surface: upload, current dashboard, history switcher, analytics, and report generation.

**Tech Stack:** FastAPI, SQLite, pandas, static HTML/CSS/JavaScript, pytest.

---

### Task 1: Persist Upload Summary

**Files:**
- Modify: `src/petrol_station_app/storage.py`
- Modify: `src/petrol_station_app/app.py`
- Test: `tests/test_api.py`

- [ ] Add `summary_json` to `upload_batches` with backward-compatible migration.
- [ ] Store `build_dashboard_summary()` output during upload validation.
- [ ] Add tests that upload once and retrieve the latest summary without re-uploading.

### Task 2: Dashboard History APIs

**Files:**
- Modify: `src/petrol_station_app/storage.py`
- Modify: `src/petrol_station_app/app.py`
- Test: `tests/test_api.py`

- [ ] Implement `latest_upload_record()`, `upload_days()`, and `upload_record_for_date(date)`.
- [ ] Add `GET /api/dashboard/current`, `GET /api/dashboard/days`, and `GET /api/dashboard/day/{business_date}`.
- [ ] Include `upload_id`, `filename`, `business_date`, `summary`, and `analytics`.

### Task 3: V2 Analytics

**Files:**
- Modify: `src/petrol_station_app/analytics.py`
- Test: `tests/test_analytics.py`

- [ ] Add historical seven-day moving average from stored daily summaries.
- [ ] Add member RFM extraction from fuel orders using available member/vehicle/customer columns.
- [ ] Add high-value member alerts derived from RFM score and spend/frequency.
- [ ] Return explicit insufficient-data or missing-identifier states instead of fake values.

### Task 4: Homepage UI

**Files:**
- Modify: `src/petrol_station_app/static/index.html`
- Modify: `src/petrol_station_app/static/app.js`
- Modify: `src/petrol_station_app/static/styles.css`
- Test: `tests/test_static_ui.py`

- [ ] Load `/api/dashboard/current` on startup and render the latest dashboard.
- [ ] Add a business-day selector using `/api/dashboard/days`.
- [ ] Move report generation into the homepage upload flow.
- [ ] Hide redundant sidebar entries for order upload and report generation.
- [ ] Render seven-day forecast, RFM, and high-value member cards below the primary charts.

### Task 5: Verification

**Files:**
- Test: all tests

- [ ] Run `.conda/python.exe -m pytest`.
- [ ] Restart `http://127.0.0.1:8765`.
- [ ] Verify health endpoint and homepage load.
