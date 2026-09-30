
// 经营分析前端纯状态模块：不触碰 DOM，便于 Node 单测。
export const PetrolAnalyticsUI = (function attachAnalyticsUI(root) {
  var ACTIONS = [
    { key: "repurchase", label: "促进复购" },
    { key: "maintain", label: "重点维护" },
    { key: "churn", label: "流失预警" },
  ];
  var DASHBOARD_TABS = ["today", "trends"];

  function createState() {
    return {
      cutoff: "", actionType: "", searchQuery: "", searchMode: false,
      followupState: "", sortBy: "rfm_score", sortOrder: "desc",
      requestTokens: { overview: 0, customers: 0, detail: 0, search: 0, platform: 0 },
      selectedCustomerId: "", viewedCustomerIds: {}, mobileDetailOpen: false,
    };
  }
  function actionLabel(key) {
    var item = ACTIONS.find(function find(definition) { return definition.key === key; });
    return item ? item.label : (key || "");
  }
  function beginRequest(state, scope) {
    var key = scope || "overview";
    state.requestTokens[key] = (state.requestTokens[key] || 0) + 1;
    return state.requestTokens[key];
  }
  function isCurrentRequest(state, scope, token) { return token === state.requestTokens[scope || "overview"]; }
  function invalidateRequests(state) { Object.keys(state.requestTokens).forEach(function bump(key) { state.requestTokens[key] += 1; }); }
  function buildOverviewQuery(state) { return state.cutoff ? "cutoff=" + encodeURIComponent(state.cutoff) : ""; }
  function buildActionQuery(state) {
    var params = ["action=" + encodeURIComponent(state.actionType)];
    if (state.cutoff) params.push("cutoff=" + encodeURIComponent(state.cutoff));
    return params.join("&");
  }
  function buildCustomerQuery(state) {
    var params = ["page_size=10", "sort_by=" + encodeURIComponent(state.sortBy || "rfm_score"), "sort_order=" + encodeURIComponent(state.sortOrder || "desc")];
    if (state.actionType) params.push("action=" + encodeURIComponent(state.actionType));
    if (state.searchQuery) params.push("search=" + encodeURIComponent(String(state.searchQuery).trim()));
    if (state.followupState) params.push("followup_state=" + encodeURIComponent(state.followupState));
    if (state.cutoff) params.push("cutoff=" + encodeURIComponent(state.cutoff));
    return params.join("&");
  }
  function buildSearchQuery(state) {
    var params = ["q=" + encodeURIComponent(String(state.searchQuery || "").trim())];
    if (state.cutoff) params.push("cutoff=" + encodeURIComponent(state.cutoff));
    return params.join("&");
  }
  function selectDefaultAction(summary) {
    for (var index = 0; index < ACTIONS.length; index += 1) {
      var info = (summary && summary[ACTIONS[index].key]) || {};
      if (info.available !== false && Number(info.recommended_count || 0) > 0) return ACTIONS[index].key;
    }
    for (var fallback = 0; fallback < ACTIONS.length; fallback += 1) {
      var candidate = (summary && summary[ACTIONS[fallback].key]) || {};
      if (candidate.available !== false) return ACTIONS[fallback].key;
    }
    return "repurchase";
  }
  function setAction(state, actionType) {
    if (!actionType || ACTIONS.some(function has(item) { return item.key === actionType; })) state.actionType = actionType || "";
    state.searchMode = false; state.selectedCustomerId = ""; state.mobileDetailOpen = false; beginRequest(state, "detail"); return state;
  }
  function setSearch(state, query) {
    state.searchQuery = String(query || "").trim(); state.searchMode = Boolean(state.searchQuery);
    state.selectedCustomerId = ""; state.mobileDetailOpen = false; beginRequest(state, "detail"); return state;
  }
  function applyStationSwitch(state) {
    state.cutoff = ""; state.actionType = ""; state.searchQuery = ""; state.searchMode = false;
    state.followupState = ""; state.sortBy = "rfm_score"; state.sortOrder = "desc";
    state.selectedCustomerId = ""; state.viewedCustomerIds = {}; state.mobileDetailOpen = false; invalidateRequests(state); return state;
  }
  function normalizeDashboardTab(value) { return DASHBOARD_TABS.indexOf(value) >= 0 ? value : "today"; }
  function dashboardTabIndex(value) { return DASHBOARD_TABS.indexOf(normalizeDashboardTab(value)); }
  function nextDashboardTab(value, key) {
    var index = dashboardTabIndex(value);
    if (key === "Home") index = 0; else if (key === "End") index = DASHBOARD_TABS.length - 1;
    else if (key === "ArrowRight" || key === "ArrowDown") index = (index + 1) % DASHBOARD_TABS.length;
    else if (key === "ArrowLeft" || key === "ArrowUp") index = (index + DASHBOARD_TABS.length - 1) % DASHBOARD_TABS.length;
    else return normalizeDashboardTab(value); return DASHBOARD_TABS[index];
  }
  function selectCustomer(state, customerId) {
    state.selectedCustomerId = String(customerId || "");
    state.mobileDetailOpen = Boolean(state.selectedCustomerId);
    beginRequest(state, "detail"); return state.selectedCustomerId;
  }
  function markCustomerViewed(state, customerId) {
    var key = String(customerId || ""); if (key) state.viewedCustomerIds[key] = true; return state;
  }
  function adjacentCustomerId(items, selectedCustomerId, direction) {
    if (!items || !items.length) return "";
    var current = items.findIndex(function find(item) { return String(item.customer_key || item.customer_id) === String(selectedCustomerId || ""); });
    if (current < 0) current = 0;
    var next = Math.min(items.length - 1, Math.max(0, current + (direction < 0 ? -1 : 1)));
    return String(items[next].customer_key || items[next].customer_id || "");
  }
  return {
    ACTIONS: ACTIONS, DASHBOARD_TABS: DASHBOARD_TABS, createState: createState, actionLabel: actionLabel,
    beginRequest: beginRequest, isCurrentRequest: isCurrentRequest, invalidateRequests: invalidateRequests,
    buildOverviewQuery: buildOverviewQuery, buildActionQuery: buildActionQuery, buildCustomerQuery: buildCustomerQuery, buildSearchQuery: buildSearchQuery,
    selectDefaultAction: selectDefaultAction, setAction: setAction, setSearch: setSearch,
    applyStationSwitch: applyStationSwitch, normalizeDashboardTab: normalizeDashboardTab,
    dashboardTabIndex: dashboardTabIndex, nextDashboardTab: nextDashboardTab,
    selectCustomer: selectCustomer, markCustomerViewed: markCustomerViewed,
    adjacentCustomerId: adjacentCustomerId,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
