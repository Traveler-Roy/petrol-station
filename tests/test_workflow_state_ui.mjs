import { dateReadOnly, effectivePermissions } from '../frontend/history-protection.js';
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

test("explicitly skipped shift report still requires price review", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: null,
    shift_report_mode: "skipped",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 5);
  assert.equal(state.orderOnly, true);
});

test("generated order-only report opens an order-only dashboard", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: null,
    shift_report_mode: "skipped",
    latest_report: { generated: true, formal_generated: true, report_basis: "orders_only", files: {} },
  });
  assert.equal(state.mode, "dashboard");
  assert.equal(state.orderOnly, true);
});

test("shift report with difference advances to review and reports attention", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "difference" }],
    business_day_status: "open",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 5);
  assert.equal(state.attentionCount, 1);
});

test("confirmed day without reports advances to generation", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 7);
});

test("confirmed difference is retained but no longer blocks report generation", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "difference" }],
    business_day_status: "confirmed",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 7);
  assert.equal(state.attentionCount, 1);
});

test("generated confirmed day becomes dashboard mode", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: { generated: true, formal_generated: true, files: { sales_daily: {} } },
  });
  assert.equal(state.mode, "dashboard");
  assert.equal(state.complete, true);
});

test('reference preview and unverified old batch never finish formal work', () => {
  for (const mode of ['preview', 'legacy_unverified']) {
    for (const orderOnly of [false, true]) {
      const state = loadWorkflow().derive({summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true }, shift_report: orderOnly ? null : {guns: []},
        shift_report_mode: orderOnly ? 'skipped' : 'pending', business_day_status: 'confirmed',
        latest_report: {generated: true, report_mode: mode, formal_generated: false, files: {sales_daily: {}}}});
      assert.equal(state.complete, false); assert.equal(state.currentStep, orderOnly ? 5 : 7); assert.equal(state.mode, 'workflow');
    }
  }
});

test("invalidated reports return a confirmed day to report generation", () => {
  const state = loadWorkflow().derive({
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: {
      generated: true,
      needs_regeneration: true,
      files: { sales_daily: {} },
    },
  });
  assert.equal(state.mode, "workflow");
  assert.equal(state.currentStep, 7);
  assert.equal(state.complete, false);
});

function runProgressRenderer(state, viewedStep) {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const start = appSource.indexOf("function renderWorkflowProgress");
  const end = appSource.indexOf("function updateTodayNavigationStatus", start);
  assert.ok(start >= 0, "renderWorkflowProgress must exist in app.js");
  assert.ok(end > start, "renderWorkflowProgress must precede updateTodayNavigationStatus");
  const rendered = [];
  const context = {
    state,
    viewedStep,
    window: { PetrolTodayWorkflowProgress: { render: (items) => rendered.push(items) } },
  };
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
  vm.runInContext(`${appSource.slice(start, end)}; renderWorkflowProgress(state, viewedStep);`, context);
  assert.equal(rendered.length, 1, "workflow progress must have one Vue render owner");
  return JSON.parse(JSON.stringify(rendered[0]));
}

function buildWorkflowTask(step, payload, state) {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const start = appSource.indexOf("function workflowSourceFilename");
  const end = appSource.indexOf("function renderCurrentWorkflowTask", start);
  assert.ok(start >= 0 && end > start, "workflow task projection must exist in app.js");
  const context = {
    step,
    payload,
    state,
    money: { format: (value) => String(value) },
    todayWorkflowAction: (id, label, className) => ({ id, label, className: className || "primary-button" }),
  };
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
  vm.runInContext(`${appSource.slice(start, end)}; globalThis.result = buildTodayWorkflowTask(step, payload, state);`, context);
  return JSON.parse(JSON.stringify(context.result));
}

test('locked historical days offer viewing and regeneration without mutation prompts', () => {
  const task=buildWorkflowTask(4,{mutation_permissions:{can_modify:false}},{});
  assert.deepEqual(task.actions.map(action=>action.id),['workflow-show-full-shift','workflow-open-report-preview']);
  assert.match(task.description,/只读/);
  assert.equal(task.confirmationFields,undefined);
});

test("order-only day marks shift steps as skipped instead of completed", () => {
  const steps = runProgressRenderer({ currentStep: 7, complete: false, orderOnly: true });

  assert.equal(steps[0].status, "已完成");
  for (const step of [steps[1], steps[5]]) {
    assert.equal(step.status, "已跳过");
    assert.equal(step.skipped, true);
    assert.equal(step.complete, false);
  }
  assert.equal(steps[6].status, "当前步骤");
  assert.equal(steps[6].current, true);
});

test("normal day keeps completed labels for finished steps", () => {
  const steps = runProgressRenderer({ currentStep: 3, complete: false });

  assert.equal(steps[0].status, "已完成");
  assert.equal(steps[1].status, "已完成");
  assert.equal(steps[2].status, "当前步骤");
  assert.equal(steps[3].status, "等待");
  for (const step of steps) {
    assert.equal(step.skipped, false);
  }
});

test("viewing an earlier step does not change authoritative workflow progress", () => {
  const steps = runProgressRenderer({ currentStep: 4, complete: false }, 1);

  assert.equal(steps[0].status, "已完成");
  assert.equal(steps[0].complete, true);
  assert.equal(steps[0].viewing, true);
  assert.equal(steps[3].status, "当前步骤");
  assert.equal(steps[3].current, true);
  assert.equal(steps[3].viewing, false);
});

test("completed order upload shows the saved source and an independent continue action", () => {
  const task = buildWorkflowTask(1, {
    business_date: "2026-06-25",
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    source_batches: [{ kind: "order", filename: "orders-0625.xlsx" }],
  }, { currentStep: 2, complete: false });

  assert.equal(task.title, "订单明细已上传");
  assert.equal(task.status, "第 1 步已完成");
  assert.ok(task.recap.some((item) => item.label === "来源文件" && item.value === "orders-0625.xlsx"));
  assert.ok(task.actions.some((item) => item.id === "workflow-continue-next-step"));
  assert.ok(task.actions.some((item) => item.id === "workflow-order-upload"));
});

test("completed shift upload shows its source and can continue without re-uploading", () => {
  const task = buildWorkflowTask(2, {
    business_date: "2026-06-25",
    summary: {}, supplements: { daily_prices: { data: { oils: [] } } }, daily_return_review: { confirmed: true },
    shift_report: {},
    source_batches: [{ kind: "shift_report", filename: "shift-0625.xlsx" }],
  }, { currentStep: 3, complete: false });

  assert.equal(task.title, "综合班报已上传");
  assert.ok(task.recap.some((item) => item.label === "来源文件" && item.value === "shift-0625.xlsx"));
  assert.ok(task.actions.some((item) => item.id === "workflow-continue-next-step"));
  assert.ok(task.actions.some((item) => item.id === "workflow-shift-upload"));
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
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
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
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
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
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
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
  vm.createContext(Object.assign(context, { dateReadOnly, effectivePermissions }));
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

 test('today prices cannot be skipped by missing or skipped shift report', () => {
 for (const payload of [{summary:{},shift_report:{}},{summary:{},shift_report:null,shift_report_mode:'skipped'}]) {
  assert.equal(PetrolWorkflow.derive(payload).currentStep,3);
  const task=buildWorkflowTask(3,payload,PetrolWorkflow.derive(payload));
  assert.equal(task.dailyPrices,true);assert.equal(task.actions.length,0);
 }
});


test('回罐核对在优惠价之后且不能因跳过班报而略过', () => {
  for (const skipped of [false,true]) {
    const payload={summary:{},supplements:{daily_prices:{oils:[]}},shift_report:skipped?null:{},shift_report_mode:skipped?'skipped':'available'};
    assert.equal(PetrolWorkflow.derive(payload).currentStep,4);
    const task=buildWorkflowTask(4,payload,PetrolWorkflow.derive(payload));
    assert.equal(task.dailyReturns,true); assert.equal(task.actions.length,0);
    payload.daily_return_review={confirmed:true};
    assert.equal(PetrolWorkflow.derive(payload).currentStep,5);
    assert.equal(buildWorkflowTask(4,payload,PetrolWorkflow.derive(payload)).actions.length,1);
    payload.daily_return_review.confirmed=false;
    assert.equal(PetrolWorkflow.derive(payload).currentStep,4);
  }
});
