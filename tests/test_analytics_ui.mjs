import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../src/petrol_station_app/static/analytics-ui.js", import.meta.url), "utf8");
function loadModule() { const context = { globalThis: {} }; vm.createContext(context); vm.runInContext(source, context); return context.globalThis.PetrolAnalyticsUI; }

test("customer workbench waits for overview before selecting a recommended group", () => {
  const state = loadModule().createState();
  assert.equal(state.actionType, ""); assert.equal(state.searchMode, false);
  assert.equal(state.followupState, ""); assert.equal(state.sortBy, "rfm_score"); assert.equal(state.sortOrder, "desc");
  assert.equal("segment" in state, false); assert.equal("page" in state, false);
});

test("action query contains only action and cutoff", () => {
  const ui = loadModule(); const state = ui.createState(); state.cutoff = "2026-07-28"; ui.setAction(state, "maintain");
  const params = new URLSearchParams(ui.buildActionQuery(state));
  assert.equal(params.get("action"), "maintain"); assert.equal(params.get("cutoff"), "2026-07-28"); assert.equal(params.get("page"), null);
});

test("default action selects first available list with recommendations", () => {
  const ui = loadModule();
  assert.equal(ui.selectDefaultAction({ repurchase: { available: true, recommended_count: 0 }, maintain: { available: true, recommended_count: 4 }, churn: { available: false } }), "maintain");
  assert.equal(ui.selectDefaultAction({ repurchase: { available: true, recommended_count: 0 }, maintain: { available: true, recommended_count: 0 } }), "repurchase");
});

test("search mode requires a nonempty query and action switch exits it", () => {
  const ui = loadModule(); const state = ui.createState();
  ui.setSearch(state, " 138123 "); assert.equal(state.searchMode, true); assert.equal(state.searchQuery, "138123");
  assert.equal(new URLSearchParams(ui.buildSearchQuery(state)).get("q"), "138123");
  ui.setAction(state, "churn"); assert.equal(state.searchMode, false); assert.equal(state.actionType, "churn");
});

test("station switch clears action search detail and expires requests", () => {
  const ui = loadModule(); const state = ui.createState(); const token = ui.beginRequest(state, "overview");
  ui.setAction(state, "maintain"); ui.setSearch(state, "客户-1"); state.selectedCustomerId = "客户-1"; ui.applyStationSwitch(state);
  assert.equal(state.actionType, ""); assert.equal(state.searchQuery, ""); assert.equal(state.selectedCustomerId, "");
  assert.equal(Object.keys(state.viewedCustomerIds).length, 0); assert.equal(state.mobileDetailOpen, false);
  assert.equal(ui.isCurrentRequest(state, "overview", token), false);
});

test("master-detail selection tracks viewed customers and adjacent navigation", () => {
  const ui = loadModule(); const state = ui.createState();
  const items = [{ customer_id: "客户-1" }, { customer_id: "客户-2" }, { customer_id: "客户-3" }];
  assert.equal(ui.ACTIONS.length, 3); assert.equal(ui.actionLabel("repurchase"), "促进复购");
  assert.equal(ui.selectCustomer(state, "客户-2"), "客户-2"); assert.equal(state.mobileDetailOpen, true);
  ui.markCustomerViewed(state, "客户-2"); assert.equal(state.viewedCustomerIds["客户-2"], true);
  assert.equal(ui.adjacentCustomerId(items, "客户-2", -1), "客户-1");
  assert.equal(ui.adjacentCustomerId(items, "客户-2", 1), "客户-3");
  assert.equal(ui.adjacentCustomerId(items, "客户-3", 1), "客户-3");
});

test("dashboard tabs still support roving keyboard navigation", () => {
  const ui = loadModule(); assert.deepEqual(Array.from(ui.DASHBOARD_TABS), ["today", "trends"]);
  assert.equal(ui.nextDashboardTab("today", "ArrowRight"), "trends"); assert.equal(ui.nextDashboardTab("trends", "Home"), "today");
});
