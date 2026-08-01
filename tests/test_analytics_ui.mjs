import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(
  new URL("../src/petrol_station_app/static/analytics-ui.js", import.meta.url),
  "utf8",
);

function loadModule() {
  const context = { globalThis: {} };
  vm.createContext(context);
  vm.runInContext(source, context);
  return context.globalThis.PetrolAnalyticsUI;
}

test("createState starts masked, unfiltered and unauthorized", () => {
  const state = loadModule().createState();
  assert.equal(state.page, 1);
  assert.equal(state.pageSize, 20);
  assert.equal(state.sortBy, "amount");
  assert.equal(state.sortOrder, "desc");
  assert.equal(state.pinToken, "");
  assert.equal(state.revealedPhone, "");
  assert.equal(state.selectedCustomerId, "");
});

test("buildCustomersQuery carries cutoff, filters, sort and pagination params", () => {
  const ui = loadModule();
  const state = ui.createState();
  state.cutoff = "2026-07-03";
  ui.setFilter(state, { segment: "stable_high_value", search: "客户/A 01" });
  state.total = 500;
  ui.setPage(state, 3);
  const query = ui.buildCustomersQuery(state);
  const params = new URLSearchParams(query);
  assert.equal(params.get("cutoff"), "2026-07-03");
  assert.equal(params.get("segment"), "stable_high_value");
  assert.equal(params.get("search"), "客户/A 01");
  assert.equal(params.get("sort_by"), "amount");
  assert.equal(params.get("sort_order"), "desc");
  assert.equal(params.get("page"), "3");
  assert.equal(params.get("page_size"), "20");
});

test("buildCustomersQuery omits empty filters and overview only carries cutoff", () => {
  const ui = loadModule();
  const state = ui.createState();
  const params = new URLSearchParams(ui.buildCustomersQuery(state));
  assert.equal(params.get("cutoff"), null);
  assert.equal(params.get("segment"), null);
  assert.equal(params.get("search"), null);
  assert.equal(ui.buildOverviewQuery(state), "");
  state.cutoff = "2026-07-01";
  assert.equal(ui.buildOverviewQuery(state), "cutoff=2026-07-01");
});

test("setFilter resets pagination to the first page", () => {
  const ui = loadModule();
  const state = ui.createState();
  state.total = 500;
  ui.setPage(state, 5);
  assert.equal(state.page, 5);
  ui.setFilter(state, { search: "abc" });
  assert.equal(state.page, 1);
  ui.setFilter(state, { sortOrder: "asc" });
  assert.equal(state.sortOrder, "asc");
  ui.setFilter(state, { sortOrder: "sideways" });
  assert.equal(state.sortOrder, "desc", "非法排序方向回落 desc");
});

test("stale responses are discarded once a newer request starts in the same scope", () => {
  const ui = loadModule();
  const state = ui.createState();
  const first = ui.beginRequest(state, "overview");
  const second = ui.beginRequest(state, "overview");
  assert.notEqual(first, second);
  assert.equal(ui.isCurrentRequest(state, "overview", first), false, "旧序号响应必须丢弃");
  assert.equal(ui.isCurrentRequest(state, "overview", second), true);
  // 不同请求域互不影响：customers 域仍在用旧序号
  const customersToken = ui.beginRequest(state, "customers");
  assert.equal(ui.isCurrentRequest(state, "customers", customersToken), true);
  assert.equal(ui.isCurrentRequest(state, "overview", second), true);
});

test("station switch clears list, detail, PIN token and revealed phone, and expires in-flight requests", () => {
  const ui = loadModule();
  const state = ui.createState();
  state.cutoff = "2026-07-03";
  ui.setFilter(state, { segment: "new_customer", search: "abc" });
  state.total = 100;
  ui.setPage(state, 2);
  state.selectedCustomerId = "C-abc123";
  ui.applyPinAuthorization(state, "token-1", 300, 1000);
  state.revealedPhone = "13800000000";
  const inFlight = ui.beginRequest(state, "overview");

  ui.applyStationSwitch(state);

  assert.equal(state.segment, "");
  assert.equal(state.search, "");
  assert.equal(state.page, 1);
  assert.equal(state.total, 0);
  assert.equal(state.selectedCustomerId, "");
  assert.equal(state.pinToken, "", "PIN 授权必须随站点切换清除");
  assert.equal(state.pinExpiresAt, 0);
  assert.equal(state.revealedPhone, "", "手机号原值必须随站点切换清除");
  assert.equal(ui.isCurrentRequest(state, "overview", inFlight), false, "切换前的在途响应必须过期");
});

test("pageCount and setPage clamp pagination within bounds", () => {
  const ui = loadModule();
  assert.equal(ui.pageCount(0, 20), 1);
  assert.equal(ui.pageCount(21, 20), 2);
  assert.equal(ui.pageCount(40, 20), 2);
  const state = ui.createState();
  state.total = 41;
  assert.equal(ui.setPage(state, 99), 3);
  assert.equal(ui.setPage(state, -2), 1);
  assert.equal(ui.setPage(state, "not-a-number"), 1);
  state.total = 0;
  assert.equal(ui.setPage(state, 5), 1, "空名单只有一页");
});

test("PIN authorization is short lived and expires by clock", () => {
  const ui = loadModule();
  const state = ui.createState();
  assert.equal(ui.isPinAuthorized(state, 1000), false);
  ui.applyPinAuthorization(state, "token-1", 300, 1000);
  assert.equal(ui.isPinAuthorized(state, 1000), true);
  assert.equal(ui.isPinAuthorized(state, 300_999), true);
  assert.equal(ui.isPinAuthorized(state, 301_001), false, "超过 TTL 即视为未授权");
  ui.clearPinAuthorization(state);
  assert.equal(ui.isPinAuthorized(state, 1000), false);
});

test("phone masking shows first three and last four, short values stay protected", () => {
  const ui = loadModule();
  assert.equal(ui.maskPhoneDisplay("13812345678"), "138****5678");
  assert.equal(ui.maskPhoneDisplay("12345"), "已保护");
  assert.equal(ui.maskPhoneDisplay(""), "已保护");
  assert.equal(ui.maskPhoneDisplay(null), "已保护");
});

test("focus trap wraps around at both ends and handles empty containers", () => {
  const ui = loadModule();
  // 正向：末尾再 Tab 回到首个
  assert.equal(ui.nextFocusIndex(2, 3, false), 0);
  assert.equal(ui.nextFocusIndex(0, 3, false), 1);
  // 反向：首个再 Shift+Tab 跳到末尾
  assert.equal(ui.nextFocusIndex(0, 3, true), 2);
  assert.equal(ui.nextFocusIndex(2, 3, true), 1);
  // 焦点不在容器内（-1）时：正向进首个，反向进末尾
  assert.equal(ui.nextFocusIndex(-1, 3, false), 0);
  assert.equal(ui.nextFocusIndex(-1, 3, true), 2);
  assert.equal(ui.nextFocusIndex(0, 0, false), -1, "空容器无可聚焦元素");
});

test("segment cards mark unavailable segments disabled with reason and no count", () => {
  const ui = loadModule();
  const cards = ui.segmentCardsModel({
    stable_high_value: { count: 3, available: true, message: "门槛 500 元" },
    churn_attention: { count: 0, available: false, message: "至少需要 14 个已确认业务日" },
  });
  assert.equal(cards.length, 5);
  const stable = cards.find((card) => card.key === "stable_high_value");
  assert.equal(stable.available, true);
  assert.equal(stable.count, 3);
  const churn = cards.find((card) => card.key === "churn_attention");
  assert.equal(churn.available, false);
  assert.equal(churn.count, 0);
  assert.match(churn.message, /14/);
  const missing = cards.find((card) => card.key === "active_repeat");
  assert.equal(missing.available, true, "缺省按可用处理，由名单接口再判断");
  assert.equal(missing.count, 0);
});

test("segment labels are customer-facing and never say member", () => {
  const ui = loadModule();
  const labels = ui.SEGMENTS.map((segment) => segment.label).join(" ");
  assert.equal(labels.includes("会员"), false);
  assert.equal(ui.segmentLabel("stable_high_value"), "稳定高价值客户");
  assert.equal(ui.segmentLabel("churn_attention"), "流失关注客户");
});
