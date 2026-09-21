import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const importSource = readFileSync(new URL("../frontend/smart-import-preview-list.js", import.meta.url), "utf8");
const historySource = readFileSync(new URL("../frontend/history-page.js", import.meta.url), "utf8");
const previewSource = readFileSync(new URL("../frontend/report-preview.js", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
const navSource = readFileSync(new URL("../frontend/global-navigation.js", import.meta.url), "utf8");

function importFixture() {
  const events = [];
  const context = {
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
    "save-return-oil-supplement": { disabled: true },
  };
  const context = {
    CustomEvent: class CustomEvent {
      constructor(type, options) { this.type = type; this.detail = options?.detail; }
    },
    window: {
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
    var returnOilRevision = { station: "甲站", date: "2026-09-20", revision: 3, saving: true, generation: 8 };
    ${appSource.slice(start, end)}
    resetStationScopedUi("乙站");
    globalThis.snapshot = { historicalBusinessDayPayload, historyDetailRequestToken, returnOilRevision };
  `, context, { filename: "app.js" });

  assert.equal(context.snapshot.historicalBusinessDayPayload, null);
  assert.equal(context.snapshot.historyDetailRequestToken, 5);
  assert.deepEqual(JSON.parse(JSON.stringify(context.snapshot.returnOilRevision)), {
    station: "", date: "", revision: 0, saving: false, generation: 9,
  });
  assert.equal(nodes["history-day-detail"].hidden, true);
  assert.equal(nodes["history-correction-tools"].hidden, true);
  assert.equal(nodes["save-return-oil-supplement"].disabled, false);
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
  vm.runInContext(historySource, context, { filename: "history-page.js" });

  context.window.PetrolHistoryPage.hideForDetail();
  assert.equal(mount.hidden, true);
  listeners.get("petrol:station-changed")({ type: "petrol:station-changed" });
  assert.equal(mount.hidden, false);
});

test("report preview discards station-scoped editor state without treating an ordinary day change as a reset", () => {
  const start = previewSource.indexOf("function resetPreviewForStation()");
  const end = previewSource.indexOf("async function loadDays()", start);
  assert.ok(start >= 0 && end > start, "preview reset must remain a component-local function");
  const context = {};
  vm.createContext(context);
  vm.runInContext(`
    function ref(value) { return { value: value }; }
    var previewRequestId = 7;
    var stopped = 0;
    function stopGrids() { stopped += 1; }
    function currentStationName() { return "乙站"; }
    var selectedDate = ref("2026-09-20");
    var stationName = ref("甲站");
    var businessDays = ref(["2026-09-20"]);
    var payload = ref({ station: "甲站" });
    var model = ref({ dirty: true });
    var loading = ref(true);
    var error = ref("旧错误");
    var notice = ref("旧提示");
    var successNotice = ref("已保存");
    var generationState = ref("failed");
    var cellInputError = ref("非法输入");
    var missingCount = ref(3);
    var busy = ref(true);
    var changes = ref(["old change"]);
    var returnOilRows = ref([{ oil: "旧油", liters: "1" }]);
    var shiftCashInput = ref("100");
    var handoverPerson = ref("甲");
    var classifiedImbalanceNote = ref("旧差异");
    var classifiedNote = ref("旧备注");
    var classifiedRevisionReason = ref("旧原因");
    var tankRows = ref([{ tank: 1 }]);
    var priceRows = ref([{ oil: "旧油" }]);
    var priceDetailRecordedBy = ref("甲");
    var priceDetailReason = ref("旧原因");
    var nonOilFormOpen = ref(true);
    var nonOilAmounts = ref({ store: "12" });
    var nonOilFormBaseline = ref("old");
    var classifiedSelectedRow = ref(3);
    var tankSelectedRow = ref(4);
    var shiftRevision = ref(9);
    var todayMode = false;
    var activeReport = ref("sales");
    var activeSection = ref("price");
    var baselineValues = new Map([["old", "value"]]);
    var baselinePayload = { station: "甲站" };
    var baselineForms = "old forms";
    var loadedDate = "2026-09-20";
    var loadedStation = "甲站";
    ${previewSource.slice(start, end)}
    resetPreviewForStation();
    globalThis.snapshot = {
      previewRequestId, stopped, selectedDate: selectedDate.value, stationName: stationName.value,
      businessDays: businessDays.value, payload: payload.value, model: model.value,
      loading: loading.value, error: error.value, busy: busy.value, changes: changes.value,
      returnOilRows: returnOilRows.value, nonOilAmounts: nonOilAmounts.value,
      activeReport: activeReport.value, activeSection: activeSection.value,
      baselineSize: baselineValues.size, baselinePayload, baselineForms, loadedDate, loadedStation,
    };
  `, context, { filename: "report-preview.js" });

  const snapshot = JSON.parse(JSON.stringify(context.snapshot));
  assert.equal(snapshot.previewRequestId, 8);
  assert.equal(snapshot.stopped, 1);
  assert.equal(snapshot.stationName, "乙站");
  assert.equal(snapshot.selectedDate, "");
  assert.deepEqual(snapshot.businessDays, []);
  assert.equal(snapshot.payload, null);
  assert.equal(snapshot.model, null);
  assert.equal(snapshot.loading, false);
  assert.equal(snapshot.error, "");
  assert.equal(snapshot.busy, false);
  assert.deepEqual(snapshot.changes, []);
  assert.deepEqual(snapshot.returnOilRows, [{ oil: "92#", liters: "" }, { oil: "95#", liters: "" }, { oil: "0#", liters: "" }]);
  assert.deepEqual(snapshot.nonOilAmounts, {});
  assert.equal(snapshot.activeReport, "payment");
  assert.equal(snapshot.activeSection, "summary");
  assert.equal(snapshot.baselineSize, 0);
  assert.equal(snapshot.baselinePayload, null);
  assert.equal(snapshot.baselineForms, "");
  assert.equal(snapshot.loadedDate, "");
  assert.equal(snapshot.loadedStation, "");
  assert.match(previewSource, /window\.addEventListener\("petrol:station-changed", resetPreviewForStation\)/);
  assert.match(previewSource, /window\.addEventListener\("petrol:business-day-changed", \(event\) => loadPreview/);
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
