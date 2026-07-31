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
