import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";
import vm from "node:vm";
import { readFileSync as readSource } from "node:fs";

const source = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");

test("conflicting product amounts are visibly blocked before confirmation", () => {
  const controller = readSource(new URL('../frontend/controllers/imports.js', import.meta.url), 'utf8');
  const start = controller.indexOf("function renderSmartImportPreview");
  const end = controller.indexOf("export async function previewSmartImportFiles", start);
  let rendered;
  const context = {
    el: () => null, clearSmartImportResults() {}, smartImportCurrentMode: () => "order",
    updateSmartImportConfirmState() {},
    importsState: {}, PetrolSmartImportPreviewList: { render: items => { rendered = items; } },
  };
  vm.createContext(context);
  vm.runInContext(`${controller.slice(start, end)}; globalThis.render = renderSmartImportPreview;`, context);
  context.render({ files: [{ id: "bad", kind: "order", status: "conflict", messages: ["订单 SYN-MULTI-SKU 实付金额口径需核对"], business_dates: [] }] });
  assert.equal(rendered[0].checked, false);
  assert.equal(rendered[0].disabled, true);
  assert.equal(rendered[0].needsAttention, true);
  assert.match(rendered[0].initialState, /不可导入/);
  assert.match(rendered[0].messages[0], /SYN-MULTI-SKU/);
});

function loadRefreshHelper(overrides) {
  const start = source.indexOf("async function refreshSmartImportAfterCommit");
  const end = source.indexOf("async function commitSmartImportPreview", start);
  assert.ok(start >= 0, "smart-import post-commit refresh helper must exist");
  assert.ok(end > start, "refresh helper must be isolated before commit");
  const context = {
    activeBusinessDate: null,
    loadDashboardDays: async () => [],
    loadDashboardDay: async () => {},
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

test("post-commit refresh completes for a saved shift without reviving the retired batch panel", async () => {
  let dashboardDaysLoaded = false;
  const context = loadRefreshHelper({
    loadDashboardDays: async () => { dashboardDaysLoaded = true; },
  });

  const refreshed = await context.refresh([]);

  assert.equal(refreshed, true);
  assert.equal(dashboardDaysLoaded, false);
  assert.doesNotMatch(source, /loadImportBatches/);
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

test("retired hub badges do not participate in saved import refresh", async () => {
  const context = loadRefreshHelper({
    refreshHubBadges: async () => { throw new Error("badge refresh failed"); },
  });

  const refreshed = await context.refresh([]);

  assert.equal(refreshed, true);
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

test('a shift report for a different day needs one dated import click', () => {
  const controller = readSource(new URL('../frontend/controllers/imports.js', import.meta.url), 'utf8');
  const start = controller.indexOf('export function smartImportSelectionMismatchReason');
  const end = controller.indexOf('export function duplicateSmartImportRecoveryDates', start);
  const row = {kind: 'shift_report', businessDateMismatch: true, expectedDate: '2026-11-04', dates: '2026-11-05'};
  const context = {selectedSmartImportRows: () => [row], importsState: {replacement: false}};
  vm.runInNewContext(controller.slice(start, end).replaceAll('export function', 'function') + ';updateSmartImportConfirmState()', context);
  assert.equal(context.importsState.confirmDisabled, false);
  assert.equal(context.importsState.confirmLabel, '导入到 2026-11-05');
  row.shiftReplacement = true;
  vm.runInNewContext('updateSmartImportConfirmState()', context);
  assert.equal(context.importsState.confirmDisabled, true);
});

test("识别期间关闭预览只释放迟到的批次", async () => {
  const controller = readSource(new URL("../frontend/controllers/imports.js", import.meta.url), "utf8");
  const fn = controller.slice(controller.indexOf("export async function previewSmartImportFiles"),
                              controller.indexOf("export function smartImportSelections")).replace("export ", "");
  const release = controller.slice(controller.indexOf("async function releaseSmartImportPreview"),
                                   controller.indexOf("export async function cancelSmartImportPreview"));
  const removed = [], opened = [];
  const owner = {isCommitting: () => false, hasPreview: () => false, startPreview: () => 1,
                 getMode: () => "order", completePreview: () => false};
  const context = {FormData, smartImportOwner: () => owner, settingsState: {}, el: () => null,
    setMessage() {}, importsState: {}, PetrolSmartImportPreviewList: {clear() {}},
    setSmartImportDialogOpen: value => opened.push(value),
    fetchJson: async () => ({preview_id: "late-upload"}),
    PetrolStationAPI: {request: async (url, opts) => removed.push([url, opts.method])}};
  vm.createContext(context);
  vm.runInContext(release + fn + "; globalThis.upload = previewSmartImportFiles", context);
  await context.upload(["test.xlsx"], "order");
  assert.deepEqual(removed, [["/api/smart-import/previews/late-upload", "DELETE"]]);
  assert.deepEqual(opened, [true]);
});
