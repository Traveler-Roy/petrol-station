import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");

function loadRefreshHelper(overrides) {
  const start = source.indexOf("async function refreshSmartImportAfterCommit");
  const end = source.indexOf("async function commitSmartImportPreview", start);
  assert.ok(start >= 0, "smart-import post-commit refresh helper must exist");
  assert.ok(end > start, "refresh helper must be isolated before commit");
  const context = {
    activeBusinessDate: null,
    loadDashboardDays: async () => [],
    loadDashboardDay: async () => {},
    loadImportBatches: async () => {},
    refreshHubBadges: () => {},
    ...overrides,
  };
  vm.createContext(context);
  vm.runInContext(`${source.slice(start, end)}; globalThis.refresh = refreshSmartImportAfterCommit;`, context);
  return context;
}

function loadDuplicateRecoveryHelper() {
  const start = source.indexOf("function duplicateSmartImportRecoveryDates");
  const end = source.indexOf("function renderSmartImportPreview", start);
  assert.ok(start >= 0, "duplicate upload recovery helper must exist");
  assert.ok(end > start, "duplicate recovery helper must be isolated before preview rendering");
  const context = {};
  vm.createContext(context);
  vm.runInContext(`${source.slice(start, end)}; globalThis.recoverDates = duplicateSmartImportRecoveryDates;`, context);
  return context;
}

test("post-commit refresh failure is contained after an order has been saved", async () => {
  let batchesLoaded = false;
  const context = loadRefreshHelper({
    loadDashboardDays: async () => { throw new Error("network refresh failed"); },
    loadImportBatches: async () => { batchesLoaded = true; },
  });

  const refreshed = await context.refresh(["2026-07-24"]);

  assert.equal(refreshed, false);
  assert.equal(context.activeBusinessDate, null);
  assert.equal(batchesLoaded, false);
});

test("post-commit refresh completes for a saved shift without dashboard reload", async () => {
  let dashboardDaysLoaded = false;
  let batchesLoaded = false;
  const context = loadRefreshHelper({
    loadDashboardDays: async () => { dashboardDaysLoaded = true; },
    loadImportBatches: async () => { batchesLoaded = true; },
  });

  const refreshed = await context.refresh([]);

  assert.equal(refreshed, true);
  assert.equal(dashboardDaysLoaded, false);
  assert.equal(batchesLoaded, true);
});

test("post-commit refresh selects the latest imported business day", async () => {
  let loadedDay = null;
  const context = loadRefreshHelper({
    loadDashboardDay: async (date) => { loadedDay = date; },
  });

  const refreshed = await context.refresh(["2026-06-25", "2026-06-29"]);

  assert.equal(refreshed, true);
  assert.equal(context.activeBusinessDate, "2026-06-29");
  assert.equal(loadedDay, "2026-06-29");
});

test("async hub badge refresh rejection is contained after a saved import", async () => {
  const context = loadRefreshHelper({
    refreshHubBadges: async () => { throw new Error("badge refresh failed"); },
  });

  const refreshed = await context.refresh([]);

  assert.equal(refreshed, false);
});

test("every successful import refreshes and returns to today workspace", () => {
  assert.match(source, /closeSmartImportAfterSuccessfulImport\(\)/);
  assert.match(source, /showView\("today"\)/);
  assert.match(source, /renderTodayWorkspace/);
});

test("duplicate-only shift upload recovers its already-imported business day", () => {
  const context = loadDuplicateRecoveryHelper();

  const dates = context.recoverDates({
    files: [{
      kind: "duplicate",
      original_kind: "shift_report",
      report_type: "shift_report",
      business_dates: ["2026-06-25"],
    }],
  }, "shift_report");

  assert.equal(JSON.stringify(dates), JSON.stringify(["2026-06-25"]));
});

test("duplicate-only order upload also recovers its existing business day", () => {
  const context = loadDuplicateRecoveryHelper();

  const dates = context.recoverDates({
    files: [{ kind: "duplicate", original_kind: "order", business_dates: ["2026-08-03"] }],
  }, "order");

  assert.equal(JSON.stringify(dates), JSON.stringify(["2026-08-03"]));
});

test("partial overlap stays in preview so new files can continue", () => {
  const context = loadDuplicateRecoveryHelper();

  const dates = context.recoverDates({
    files: [
      { kind: "duplicate", original_kind: "order", business_dates: ["2026-08-01"] },
      { kind: "order", business_dates: ["2026-08-02"] },
    ],
  }, "order");

  assert.equal(JSON.stringify(dates), JSON.stringify([]));
});
