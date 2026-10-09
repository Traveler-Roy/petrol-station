# Shift Handover Workbench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the overloaded shift entry table with a gun-number oriented handover workflow: batch handover by outgoing staff, single-gun review by incoming staff.

**Architecture:** Keep the first version in the existing static app. Maintain a client-side `shiftRecords` array keyed by gun number, render the dashboard/status cards/forms from that state, and map records back to existing `gun_rows` when generating reports.

**Tech Stack:** Static HTML/CSS/JavaScript, FastAPI report API, pytest static and report tests.

---

### Task 1: Test the New Workflow Shape

**Files:**
- Modify: `tests/test_static_ui.py`

- [ ] Add a test asserting the shift page contains `shift-summary-grid`, `gun-status-board`, `batch-handover-form`, and `takeover-review-form`.
- [ ] Add a test asserting `app.js` contains `shiftRecords`, `submitBatchHandover`, `submitTakeoverReview`, `renderShiftWorkbench`, and `collectShiftInput`.
- [ ] Run `.\.conda\python.exe -m pytest tests\test_static_ui.py -q` and verify the new test fails before implementation.

### Task 2: Replace the Shift Page Layout

**Files:**
- Modify: `src/petrol_station_app/static/index.html`

- [ ] Replace the raw table modules inside `section[data-view="shift"]` with:
  - shift dashboard cards
  - gun status board
  - batch handover form
  - takeover review form
  - selected gun detail panel
- [ ] Keep existing IDs used by report generation where relevant: `station-name`, `cash-actual`, `handover-leader`, `takeover-leader`.

### Task 3: Implement the Client State Model

**Files:**
- Modify: `src/petrol_station_app/static/app.js`

- [ ] Introduce `shiftRecords`, one record per gun.
- [ ] Render each gun status card from `shiftRecords`.
- [ ] Implement `submitBatchHandover()` to update all selected gun records with outgoing staff, staff ID, time range, end meter, and returned liters.
- [ ] Implement `submitTakeoverReview()` to confirm one selected pending gun with incoming staff, staff ID, takeover meter, and notes.
- [ ] Keep `collectShiftInput()` returning `gun_rows` compatible with report generation.

### Task 4: Style the Workbench

**Files:**
- Modify: `src/petrol_station_app/static/styles.css`

- [ ] Add compact dashboard cards.
- [ ] Add readable gun status cards with clear state colors.
- [ ] Add two side-by-side workflow panels for handover and review.
- [ ] Ensure the page does not require scanning a huge table before acting.

### Task 5: Verify

**Files:**
- Test: `tests/test_static_ui.py`
- Test: browser at `http://127.0.0.1:8765`

- [ ] Run `.\.conda\python.exe -m pytest -q`.
- [ ] Restart the local server.
- [ ] Use Playwright to verify: batch handover on multiple guns changes their status to pending; takeover review on one gun changes it to completed; `collectShiftInput().gun_rows` contains the computed rows.
