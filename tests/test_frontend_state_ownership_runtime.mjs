import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";
import vm from "node:vm";
import { createReportSession } from "../frontend/report-session.js";

const importSource = readFileSync(new URL("../frontend/smart-import-preview-list.js", import.meta.url), "utf8");
const historySource = readFileSync(new URL("../frontend/history-page.js", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
const navSource = readFileSync(new URL("../frontend/global-navigation.js", import.meta.url), "utf8");

test("confirmer draft survives same-day refresh but clears when the business day changes", () => {
  const start = appSource.indexOf("function renderDashboardPayload");
  const end = appSource.indexOf("function formatNumber", start);
  const context = {
    confirmedByDraft: "值班员", latestBusinessDayPayload: { business_date: "2026-09-20" },
    activeBusinessDate: "2026-09-20", window: {},
    renderShiftReportPanel() {}, renderTodayWorkspace() {}, setMessage() {}, updateGlobalNav() {},
  };
  vm.createContext(context);
  vm.runInContext(appSource.slice(start, end), context);
  context.renderDashboardPayload({ business_date: "2026-09-20" });
  assert.equal(context.confirmedByDraft, "值班员");
  context.renderDashboardPayload({ business_date: "2026-09-21" });
  assert.equal(context.confirmedByDraft, "");
  context.confirmedByDraft = "另一值班员";
  context.renderDashboardPayload(null);
  assert.equal(context.confirmedByDraft, "");
});

function importFixture() {
  const events = [];
  const context = {
    FinancialFactEditor: {},
    HistoricalImportDetails: {},
    CustomEvent: class CustomEvent {
      constructor(type, options) { this.type = type; this.detail = options?.detail; }
    },
    document: { activeElement: null, getElementById: () => null },
    window: {
      PetrolVue: { reactive: (value) => value },
      dispatchEvent: (event) => events.push(event),
    },
  };
  vm.createContext(context);
  vm.runInContext(importSource, context, { filename: "smart-import-preview-list.js" });
  return { owner: context.window.PetrolSmartImportPreviewList, events };
}

test("smart-import preview owner rejects stale station sessions and keeps selections locally", () => {
  const { owner } = importFixture();
  assert.equal(owner.preparePicker(null, "shift_report"), true);
  assert.equal(owner.getState().mode, "shift_report");

  const first = owner.startPreview("甲站", "order");
  const replacement = owner.startPreview("乙站", "shift_report");
  assert.equal(owner.completePreview({ preview_id: "old" }, "甲站", first), false, "old upload response must not reopen a preview after changing scope");
  assert.equal(owner.completePreview({ preview_id: "new" }, "乙站", replacement), true);
  owner.render([
    { id: "file-1", checked: true, needsBusinessDate: true, orderBusinessDate: "2026-09-21", requiresRowExclusion: true, excludeInvalidRowsConfirmed: true },
    { id: "file-2", checked: false, needsBusinessDate: false },
  ]);

  assert.deepEqual(JSON.parse(JSON.stringify(owner.getSelections())), [
    { file_id: "file-1", selected: true, order_business_date: "2026-09-21", confirm_exclude_invalid_rows: true },
    { file_id: "file-2", selected: false, order_business_date: null, confirm_exclude_invalid_rows: false },
  ]);
  assert.equal(owner.startCommit("甲站"), null, "a preview is never committable from another station");
  const commit = owner.startCommit("乙站");
  assert.equal(commit.preview.preview_id, "new");
  assert.equal(owner.isCommitting(), true);
  owner.finishCommit(commit.token);
  owner.markCommitted(false);
  assert.equal(owner.isCommitted(), true);
  assert.equal(owner.hasPreview(), false);

  const discarded = owner.discard();
  assert.equal(discarded.previewId, null);
  assert.equal(owner.getState().stationKey, "");
  assert.deepEqual(JSON.parse(JSON.stringify(owner.getState().items)), []);
});

test("station reset invalidates history, delegates Vue state resets, and publishes a semantic context event", () => {
  const start = appSource.indexOf("function resetHistoryForStationSwitch");
  const end = appSource.indexOf("const money =", start);
  assert.ok(start >= 0 && end > start, "station reset boundary must remain isolated before global rendering helpers");
  const events = [];
  const calls = [];
  const nodes = {
    "history-day-detail": { hidden: false },
    "history-correction-tools": { hidden: false },
  };
  const context = {
    confirmedByDraft: "甲站确认人",
    shiftConfirmedBy: { "2026-09-20": "甲站确认人" },
    CustomEvent: class CustomEvent {
      constructor(type, options) { this.type = type; this.detail = options?.detail; }
    },
    window: {
      PetrolHistoryPage: { resetForStation() {} },
      PetrolSupplementEditor: { resetForStation: (station) => calls.push(["supplement", station]) },
      dispatchEvent: (event) => events.push(event),
    },
    el: (id) => nodes[id] || null,
    resetAnalyticsForStationSwitch: () => calls.push(["analytics"]),
  };
  vm.createContext(context);
  vm.runInContext(`
    var historicalBusinessDayPayload = { business_date: "2026-09-20" };
    var historyDetailRequestToken = 4;
    ${appSource.slice(start, end)}
    resetStationScopedUi("乙站");
    globalThis.snapshot = { historicalBusinessDayPayload, historyDetailRequestToken };
  `, context, { filename: "app.js" });

  assert.equal(context.snapshot.historicalBusinessDayPayload, null);
  assert.equal(context.snapshot.historyDetailRequestToken, 5);
  assert.equal(context.detailOpen, false);
  assert.equal(context.section, "");
  assert.equal(context.confirmedByDraft, "");
  assert.equal(Object.keys(context.shiftConfirmedBy).length, 0);
  assert.deepEqual(calls, [["supplement", "乙站"], ["analytics"]]);
  assert.deepEqual(events.map((event) => [event.type, event.detail.stationName]), [["petrol:station-changed", "乙站"]]);
});

test("history page owns its list visibility and resets through the station event", () => {
  const listeners = new Map();
  const mount = { hidden: false };
  const context = {
    document: { getElementById: (id) => (id === "business-day-history-list" ? mount : null) },
    window: {
      addEventListener: (name, listener) => listeners.set(name, listener),
    },
  };
  vm.createContext(context);
  vm.runInContext(historySource + "\nglobalThis.historyModel = panelState;", context, { filename: "history-page.js" });

  context.window.PetrolHistoryPage.hideForDetail();
  assert.equal(context.historyModel.visible, false);
  context.window.PetrolHistoryPage.resetForStation();
  assert.equal(context.historyModel.visible, true);
});

// The full-page navigation test exercises the editor and the top-bar selectors.
// Here we exercise the actual save session, including returning to the same station.
test("a late save cannot finish the new session after switching away and back", () => {
  let station = "甲站";
  const session = createReportSession(() => ({ station, date: "2026-09-30" }));
  const original = session.capture();
  session.start(original);
  station = "乙站";
  session.reset();
  assert.equal(session.inFlight, null);
  assert.equal(session.isCurrent(original), false);

  station = "甲站";
  session.reset();
  const next = session.capture();
  session.start(next);
  session.finish(original);
  assert.equal(session.isCurrent(original), false);
  assert.equal(session.isCurrent(next), true);
  assert.equal(session.inFlight, next);
});

test("global navigation reports selection intent without pre-writing global station or business-day state", () => {
  const topBar = navSource.slice(navSource.indexOf("const TopBar"), navSource.indexOf("let drawerApp"));
  assert.doesNotMatch(topBar, /v-model="nav\.(activeBusinessDate|activeStation)"/);
  assert.match(topBar, /:value="nav\.activeBusinessDate"/);
  assert.match(topBar, /:value="nav\.activeStation"/);

  const appGlobals = appSource.slice(0, appSource.indexOf("function beginDayRequestEpoch"));
  for (const retiredGlobal of ["smartImportPreview", "smartImportLastTrigger", "smartImportCommitted", "smartImportCommitting", "smartImportMode"]) {
    assert.doesNotMatch(appGlobals, new RegExp(`\\b(?:let|const|var)\\s+${retiredGlobal}\\b`));
  }
  const selectionBridge = appSource.slice(appSource.indexOf("function smartImportSelections"), appSource.indexOf("function updateSmartImportPreviewResults"));
  assert.doesNotMatch(selectionBridge, /document\.querySelectorAll/);
  assert.match(selectionBridge, /getSelections/);

  const historyReset = appSource.slice(appSource.indexOf("function resetHistoryForStationSwitch"), appSource.indexOf("function resetStationScopedUi"));
  assert.match(appSource, /window\.dispatchEvent\(new CustomEvent\("petrol:station-changed"/);
  assert.doesNotMatch(historyReset, /business-day-history-list/);
});
