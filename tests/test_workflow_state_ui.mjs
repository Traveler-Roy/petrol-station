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

function makeWorkflowSteps() {
  return [1, 2, 3, 4, 5].map((n) => {
    const classes = new Set();
    const status = { textContent: "" };
    return {
      dataset: { workflowStep: String(n) },
      classList: {
        toggle: (name, on) => {
          if (on) classes.add(name);
          else classes.delete(name);
        },
      },
      querySelector: (selector) => (selector === "small" ? status : null),
      status,
      classes,
    };
  });
}

function runProgressRenderer(steps, state) {
  const appSource = readFileSync(new URL("../src/petrol_station_app/static/app.js", import.meta.url), "utf8");
  const start = appSource.indexOf("function renderWorkflowProgress");
  const end = appSource.indexOf("function updateTodayNavigationStatus", start);
  assert.ok(start >= 0, "renderWorkflowProgress must exist in app.js");
  assert.ok(end > start, "renderWorkflowProgress must precede updateTodayNavigationStatus");
  const context = { document: { querySelectorAll: () => steps }, state };
  vm.createContext(context);
  vm.runInContext(`${appSource.slice(start, end)}; renderWorkflowProgress(state);`, context);
}

test("order-only day marks shift steps as skipped instead of completed", () => {
  const steps = makeWorkflowSteps();

  runProgressRenderer(steps, { currentStep: 5, complete: false, orderOnly: true });

  assert.equal(steps[0].status.textContent, "已完成");
  for (const step of steps.slice(1, 4)) {
    assert.equal(step.status.textContent, "已跳过");
    assert.ok(step.classes.has("skipped"));
    assert.ok(!step.classes.has("complete"));
  }
  assert.equal(steps[4].status.textContent, "当前步骤");
  assert.ok(steps[4].classes.has("current"));
});

test("normal day keeps completed labels for finished steps", () => {
  const steps = makeWorkflowSteps();

  runProgressRenderer(steps, { currentStep: 3, complete: false });

  assert.equal(steps[0].status.textContent, "已完成");
  assert.equal(steps[1].status.textContent, "已完成");
  assert.equal(steps[2].status.textContent, "当前步骤");
  assert.equal(steps[3].status.textContent, "等待");
  for (const step of steps) {
    assert.ok(!step.classes.has("skipped"));
  }
});
