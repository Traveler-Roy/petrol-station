import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(
  new URL("../src/petrol_station_app/static/workflow-state.js", import.meta.url),
  "utf8",
);

function loadWorkflow() {
  const context = { globalThis: {} };
  vm.createContext(context);
  vm.runInContext(source, context);
  return context.globalThis.PetrolWorkflow;
}

test("empty day starts at order upload", () => {
  const state = loadWorkflow().derive(null);
  assert.equal(state.currentStep, 1);
  assert.equal(state.mode, "workflow");
});

test("order day without shift report advances to step two", () => {
  const state = loadWorkflow().derive({ summary: {}, shift_report: null });
  assert.equal(state.currentStep, 2);
});

test("order day exposes a live dashboard before the workflow is complete", () => {
  const workflow = loadWorkflow();
  assert.equal(workflow.shouldShowLiveDashboard({ summary: {}, shift_report: null }), true);
  assert.equal(workflow.shouldShowLiveDashboard(null), false);
});

test("explicitly skipped shift report advances order-only day to report generation", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: null,
    shift_report_mode: "skipped",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 5);
  assert.equal(state.orderOnly, true);
});

test("generated order-only report opens an order-only dashboard", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: null,
    shift_report_mode: "skipped",
    latest_report: { generated: true, report_basis: "orders_only", files: {} },
  });
  assert.equal(state.mode, "dashboard");
  assert.equal(state.orderOnly, true);
});

test("shift report with difference advances to review and reports attention", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "difference" }],
    business_day_status: "open",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 3);
  assert.equal(state.attentionCount, 1);
});

test("confirmed day without reports advances to generation", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 5);
});

test("confirmed difference is retained but no longer blocks report generation", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "difference" }],
    business_day_status: "confirmed",
    latest_report: { generated: false, files: {} },
  });
  assert.equal(state.currentStep, 5);
  assert.equal(state.attentionCount, 1);
});

test("generated confirmed day becomes dashboard mode", () => {
  const state = loadWorkflow().derive({
    summary: {},
    shift_report: { guns: [] },
    reconciliation: [{ key: "shift_net_volume", status: "matched" }],
    business_day_status: "confirmed",
    latest_report: { generated: true, files: { sales_daily: {} } },
  });
  assert.equal(state.mode, "dashboard");
  assert.equal(state.complete, true);
});

test("invalidated reports return a confirmed day to report generation", () => {
  const state = loadWorkflow().derive({
    summary: {},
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
  assert.equal(state.currentStep, 5);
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
  vm.createContext(context);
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
  vm.createContext(context);
  vm.runInContext(`${appSource.slice(start, end)}; globalThis.result = buildTodayWorkflowTask(step, payload, state);`, context);
  return JSON.parse(JSON.stringify(context.result));
}

test("order-only day marks shift steps as skipped instead of completed", () => {
  const steps = runProgressRenderer({ currentStep: 5, complete: false, orderOnly: true });

  assert.equal(steps[0].status, "已完成");
  for (const step of steps.slice(1, 4)) {
    assert.equal(step.status, "已跳过");
    assert.equal(step.skipped, true);
    assert.equal(step.complete, false);
  }
  assert.equal(steps[4].status, "当前步骤");
  assert.equal(steps[4].current, true);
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
    summary: {},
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
    summary: {},
    shift_report: {},
    source_batches: [{ kind: "shift_report", filename: "shift-0625.xlsx" }],
  }, { currentStep: 3, complete: false });

  assert.equal(task.title, "综合班报已上传");
  assert.ok(task.recap.some((item) => item.label === "来源文件" && item.value === "shift-0625.xlsx"));
  assert.ok(task.actions.some((item) => item.id === "workflow-continue-next-step"));
  assert.ok(task.actions.some((item) => item.id === "workflow-shift-upload"));
});
