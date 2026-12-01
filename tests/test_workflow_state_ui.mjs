import { buildTodayWorkflowTask } from '../frontend/today-workflow-model.js';
import { dateReadOnly } from '../frontend/business-date-permissions.js';
import assert from "node:assert/strict";
import { readFileSync } from "./frontend-fixture-source.mjs";
import test from "node:test";
import vm from "node:vm";

import { PetrolWorkflow } from "../frontend/workflow-state.js";
function loadWorkflow() { return PetrolWorkflow; }

test("empty day starts at order upload", () => {
  const state = loadWorkflow().derive(null);
  assert.equal(state.currentStep, 1);
  assert.equal(state.mode, "workflow");
});

test("order day without shift report advances to step two", () => {
  const state = loadWorkflow().derive({ summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true }, shift_report: null });
  assert.equal(state.currentStep, 2);
});

test("order day exposes a live dashboard before the workflow is complete", () => {
  const workflow = loadWorkflow();
  assert.equal(workflow.shouldShowLiveDashboard({ summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true }, shift_report: null }), true);
  assert.equal(workflow.shouldShowLiveDashboard(null), false);
});

test("班报上传或跳过后均进入回罐核对，确认后完成资料准备", () => {
  for (const orderOnly of [false, true]) {
    const payload = {summary: {}, shift_report: orderOnly ? null : {guns: []},
      shift_report_mode: orderOnly ? 'skipped' : 'pending'};
    const pending = PetrolWorkflow.derive(payload);
    assert.equal(pending.currentStep, 3);
    assert.equal(pending.complete, false);
    assert.equal(PetrolWorkflow.progressItems(pending)[1].skipped, orderOnly);
    assert.equal(buildTodayWorkflowTask(3, payload, pending).dailyReturns, true);
    const ready = PetrolWorkflow.derive({...payload, daily_return_review: {confirmed: true}});
    assert.equal(ready.mode, 'ready');
    assert.equal(buildTodayWorkflowTask(null, payload, ready).actions[0].id, 'workflow-open-report-preview');
  }
});

test("查看前一步时保留当前进度与上传文件", () => {
  const payload = {summary: {}, shift_report: {}, source_batches: [
    {kind: 'order', filename: 'order.xlsx'}, {kind: 'shift_report', filename: 'shift.xlsx'}]};
  const state = PetrolWorkflow.derive(payload);
  const steps = PetrolWorkflow.progressItems(state, 1);
  assert.ok(steps[0].viewing && steps[2].current);
  assert.equal(buildTodayWorkflowTask(1, payload, state).recap[0].value, 'order.xlsx');
  assert.equal(buildTodayWorkflowTask(2, payload, state).recap[0].value, 'shift.xlsx');
});

function loadPriceDetailGate() {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const start = appSource.indexOf("const previewDraftGuards = new Set();");
  const end = appSource.indexOf("function askUnsavedPreview", start);
  assert.ok(start >= 0 && end > start, "price-detail gate must remain in app.js ownership");
  const dialogs = [];
  class FakeElement {
    constructor(tagName) {
      this.tagName = tagName;
      this.children = [];
      this.listeners = {};
      this.open = false;
      this.isConnected = true;
    }
    append(...children) { this.children.push(...children); }
    addEventListener(name, listener) { (this.listeners[name] ||= []).push(listener); }
    showModal() { this.open = true; }
    close() { this.open = false; }
    remove() { this.isConnected = false; }
    focus() {}
    querySelector(selector) {
      if (selector !== "button") return null;
      const find = (node) => node.tagName === "button" ? node : node.children.map(find).find(Boolean);
      return this.children.map(find).find(Boolean) || null;
    }
    buttons() {
      return this.children.flatMap((node) => node.tagName === "button" ? [node] : node.buttons());
    }
    click() { for (const listener of this.listeners.click || []) listener(); }
  }
  const context = {
    requestDecision(options) {
      let resolve;
      const promise = new Promise(done => { resolve = done; });
      const dialog = new FakeElement('dialog');
      const finish = value => { dialog.close(); dialog.remove(); resolve(value); };
      for (const item of options.buttons) {
        const button = new FakeElement('button'); button.className = item.className;
        button.addEventListener('click', () => finish(item.value)); dialog.append(button);
      }
      dialogs.push(dialog); dialog.showModal(); return { promise, finish };
    },
    activeBusinessDate: "2026-06-25",
    latestBusinessDayPayload: { business_date: "2026-06-25", supplement_requirements: [{ key: "price_detail", status: "missing" }] },
    stationSettings: { active_station: "甲站" },
    document: {
      body: { append: (dialog) => dialogs.push(dialog) },
      createElement: (tagName) => new FakeElement(tagName),
    },
  };
  vm.createContext(Object.assign(context, { dateReadOnly }));
  vm.runInContext(`${appSource.slice(start, end)}
    globalThis.gate = {
      request: requestTodayPriceDetailResolution,
      invalidate: invalidateTodayPriceDetailResolution,
      changeDate: (date) => { activeBusinessDate = date; latestBusinessDayPayload.business_date = date; },
      changeStation: (name) => { stationSettings.active_station = name; },
      acknowledgementCount: () => todayPriceDetailLaterChoices.size,
    };`, context);
  return { gate: context.gate, dialogs };
}

test("concurrent quick-detail checks reuse one dialog with explicit primary and secondary actions", async () => {
  const { gate, dialogs } = loadPriceDetailGate();
  const first = gate.request("2026-06-25", "missing");
  const second = gate.request("2026-06-25", "missing");
  assert.equal(first, second, "same station/day must reuse the exact pending promise");
  assert.equal(dialogs.length, 1);
  assert.deepEqual(dialogs[0].buttons().map((button) => button.className), ["primary-button", "secondary-button"]);
  dialogs[0].buttons()[1].click();
  assert.deepEqual(await Promise.all([first, second]), ["later", "later"]);
});

test("a quick-detail choice becomes stale when the station or business day changes", async () => {
  const { gate, dialogs } = loadPriceDetailGate();
  const first = gate.request("2026-06-25", "missing");
  gate.changeDate("2026-06-26");
  dialogs[0].buttons()[1].click();
  assert.equal(await first, "stale");
  assert.equal(gate.acknowledgementCount(), 0);

  const second = gate.request("2026-06-26", "missing");
  gate.changeStation("乙站");
  gate.invalidate();
  assert.equal(await second, "stale");
  assert.equal(gate.acknowledgementCount(), 0);
  assert.equal(dialogs.length, 2);
  assert.equal(dialogs.every((dialog) => !dialog.open), true);
});

test("navigation runs only the current owner's draft guard and ignores hidden stale workbenches", async () => {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const registryStart = appSource.indexOf("const previewDraftGuards = new Set();");
  const registryEnd = appSource.indexOf("function askUnsavedPreview", registryStart);
  const navigationStart = appSource.indexOf("async function showView", registryEnd);
  const navigationEnd = appSource.indexOf("\nfunction reportHistoryRows", navigationStart);
  assert.ok(registryStart >= 0 && registryEnd > registryStart && navigationStart > registryEnd && navigationEnd > navigationStart);
  const panels = ["today", "report-preview", "help"].map((view) => ({
    dataset: { view },
    active: view === "report-preview",
    classList: {
      contains(name) { return name === "active" && panelsState.get(view); },
      toggle(name, value) { if (name === "active") panelsState.set(view, value); },
    },
  }));
  const panelsState = new Map(panels.map((panel) => [panel.dataset.view, panel.active]));
  const navUpdates = [];
  const context = {
    validViews: new Set(["today", "report-preview", "help"]),
    navigation: { view: "report-preview" },
    shellState: {activeBusinessDate: ''},
    nextTick: async () => {},
    commitView: (view) => { context.navigation.view = view; for (const key of panelsState.keys()) panelsState.set(key, key === view); },
    activeBusinessDate: "",
    viewRequestEpoch: 0,
    stationSwitchEpoch: 0,
    document: {
      querySelector(selector) {
        if (selector === ".view-panel.active") return panels.find((panel) => panel.classList.contains("active")) || null;
        if (selector === ".app-shell") return { classList: { toggle() {} } };
        return null;
      },
      querySelectorAll(selector) { return selector === ".view-panel" ? panels : []; },
    },
    window: { dispatchEvent() {} },
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
    history: { replaceState() {} },
    updateGlobalNav: (state) => navUpdates.push(state),
    loadDashboardDay: async () => true,
    loadBusinessDayHistory() {},
    loadStationSettings() {},
    loadAnalyticsDashboard() {},
    loadCustomerAnalysisView() {},
  };
  vm.createContext(Object.assign(context, { dateReadOnly }));
  vm.runInContext(`${appSource.slice(registryStart, registryEnd)}\n${appSource.slice(navigationStart, navigationEnd)}\n` +
    "globalThis.navigation = { view: \"report-preview\", registerDraftGuard, showView, guards: previewDraftGuards };", context);

  let reportHasUnsaved = true;
  let hiddenTodayHasUnsaved = true;
  let hiddenSupplementHasUnsaved = true;
  let promptCount = 0;
  let hiddenCalls = 0;
  let releaseReportSave;
  const reportSave = new Promise((resolve) => { releaseReportSave = resolve; });
  context.navigation.registerDraftGuard(async () => {
    if (!reportHasUnsaved) return true;
    promptCount += 1;
    await reportSave;
    reportHasUnsaved = false; // 模拟当前 owner 的保存完成及其 hasUnsaved 清除
    return !reportHasUnsaved;
  }, { owner: "report-preview", scope: "report-preview", isActive: () => panelsState.get("report-preview") });
  // Simulate stale hidden mounts that still report active; scope must isolate them too.
  context.navigation.registerDraftGuard(async () => {
    hiddenCalls += 1;
    return !hiddenTodayHasUnsaved;
  }, { owner: "today-workbench", scope: "today", isActive: () => true });
  context.navigation.registerDraftGuard(async () => {
    hiddenCalls += 1;
    return !hiddenSupplementHasUnsaved;
  }, { owner: "supplement-editor", scope: "history", isActive: () => true });

  const navigation = context.navigation.showView("help");
  const duplicateNavigation = context.navigation.showView("help");
  assert.equal(await duplicateNavigation, false, "a second click while the owner prompt is pending must not open another dialog");
  assert.equal(promptCount, 1);
  releaseReportSave();
  assert.notEqual(await navigation, false);
  assert.equal(reportHasUnsaved, false);
  assert.equal(hiddenTodayHasUnsaved, true);
  assert.equal(hiddenSupplementHasUnsaved, true);
  assert.equal(promptCount, 1);
  assert.equal(hiddenCalls, 0);
  assert.equal(panelsState.get("help"), true, "the requested page becomes active after the current owner's save");
  assert.equal(navUpdates.length, 1);
  assert.equal(navUpdates[0].activeView, "help");
});

test("并发班报确认入口共享同一动作锁，且只发送一次 POST", async () => {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const lockStart = appSource.indexOf("const previewDraftGuards = new Set();");
  const lockEnd = appSource.indexOf("async function guardPreviewNavigation", lockStart);
  const confirmStart = appSource.indexOf("async function confirmShiftReport", lockEnd);
  const confirmEnd = appSource.indexOf("\nfunction historyStatusLabel", confirmStart);
  assert.ok(lockStart >= 0 && lockEnd > lockStart && confirmStart > lockEnd && confirmEnd > confirmStart);
  let resolvePriceDetail;
  let resolutionCalls = 0;
  const posts = [];
  const context = {
    activeBusinessDate: "2026-06-25",
    latestBusinessDayPayload: { business_date: "2026-06-25" },
    stationSettings: { active_station: "甲站" },
    stationSwitchEpoch: 0,
    dayRequestEpoch: 0,
    viewedWorkflowStep: 3,
    handoverClosing: false,
    shiftConfirmedBy: {}, pendingActions: {}, confirmedByDraft: "值班员", confirmedReasonDraft: "",
    el: () => ({ value: "值班员" }),
    requestTodayPriceDetailResolution: () => {
      resolutionCalls += 1;
      return new Promise((resolve) => { resolvePriceDetail = resolve; });
    },
    window: { PetrolAppBridge: { openTodayPriceDetail: async () => {} } },
    fetchJson: async (url, options) => { posts.push({ url, options }); return { confirmed_by: "值班员" }; },
    setMessage() {},
    showToast() {},
    logOperation() {},
    loadDashboardDay: async () => true,
  };
  vm.createContext(Object.assign(context, { dateReadOnly }));
  vm.runInContext(`${appSource.slice(lockStart, lockEnd)}
    ${appSource.slice(confirmStart, confirmEnd)}
    globalThis.confirm = confirmShiftReport;`, context);
  const button = { id: "confirm-test", disabled: false, isConnected: true };
  const first = context.confirm(button);
  const second = context.confirm({ disabled: false, isConnected: true });
  assert.equal(resolutionCalls, 1);
  assert.equal(context.pendingActions[button.id], true);
  assert.equal(posts.length, 0);
  resolvePriceDetail("later");
  await Promise.all([first, second]);
  assert.equal(posts.length, 1);
  assert.equal(JSON.parse(posts[0].options.body).reason, '');
  assert.match(posts[0].url, /2026-06-25\/confirm-shift-report$/);
  assert.equal(context.pendingActions[button.id], false);
});

test("班报确认 POST 发出后切站/切日，晚到响应不改写当前界面", async () => {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const lockStart = appSource.indexOf("const previewDraftGuards = new Set();");
  const lockEnd = appSource.indexOf("async function guardPreviewNavigation", lockStart);
  const confirmStart = appSource.indexOf("async function confirmShiftReport", lockEnd);
  const confirmEnd = appSource.indexOf("\nfunction historyStatusLabel", confirmStart);
  let resolvePriceDetail;
  let resolvePost;
  let signalPostStarted;
  const postStarted = new Promise((resolve) => { signalPostStarted = resolve; });
  const posts = [];
  const messages = [];
  const toasts = [];
  const logs = [];
  const dashboardLoads = [];
  const context = {
    activeBusinessDate: "2026-06-25",
    latestBusinessDayPayload: { business_date: "2026-06-25" },
    stationSettings: { active_station: "甲站" },
    stationSwitchEpoch: 0,
    dayRequestEpoch: 0,
    viewedWorkflowStep: 3,
    handoverClosing: false,
    shiftConfirmedBy: {}, pendingActions: {}, confirmedByDraft: "值班员", confirmedReasonDraft: "合成确认原因",
    el: () => ({ value: "值班员" }),
    requestTodayPriceDetailResolution: () => new Promise((resolve) => { resolvePriceDetail = resolve; }),
    window: { PetrolAppBridge: { openTodayPriceDetail: async () => {} } },
    fetchJson: (url, options) => {
      posts.push({ url, options });
      signalPostStarted();
      return new Promise((resolve) => { resolvePost = resolve; });
    },
    setMessage: (...args) => messages.push(args),
    showToast: (...args) => toasts.push(args),
    logOperation: (...args) => logs.push(args),
    loadDashboardDay: async (date) => { dashboardLoads.push(date); },
  };
  vm.createContext(Object.assign(context, { dateReadOnly }));
  vm.runInContext(`${appSource.slice(lockStart, lockEnd)}
    ${appSource.slice(confirmStart, confirmEnd)}
    globalThis.confirm = confirmShiftReport;`, context);

  const pending = context.confirm({ disabled: false, isConnected: true });
  resolvePriceDetail("later");
  await postStarted;
  assert.equal(posts.length, 1, "the confirmation write must already have been emitted");
  assert.equal(posts[0].options.stationName, "甲站");

  context.stationSettings.active_station = "乙站";
  context.activeBusinessDate = "2026-06-26";
  context.latestBusinessDayPayload.business_date = "2026-06-26";
  context.stationSwitchEpoch += 1;
  context.dayRequestEpoch += 1;
  resolvePost({ confirmed_by: "值班员" });
  await pending;

  assert.deepEqual(JSON.parse(JSON.stringify(context.shiftConfirmedBy)), {});
  assert.deepEqual(messages, []);
  assert.deepEqual(toasts, []);
  assert.deepEqual(logs, []);
  assert.deepEqual(dashboardLoads, [], "a stale response must not reload the old day in the new station");
});
