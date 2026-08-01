// 经营分析 V2 前端纯状态模块：不触碰 DOM，便于 Node 单测。
// app.js 通过 globalThis.PetrolAnalyticsUI 使用；tests/test_analytics_ui.mjs 直接加载。
(function attachAnalyticsUI(root) {
  var SEGMENTS = [
    { key: "stable_high_value", label: "稳定高价值客户" },
    { key: "single_high_spend", label: "单次高消费客户" },
    { key: "active_repeat", label: "活跃复购客户" },
    { key: "churn_attention", label: "流失关注客户" },
    { key: "new_customer", label: "新客户" },
  ];

  var SORT_OPTIONS = [
    { value: "amount", label: "累计油品实收" },
    { value: "orders", label: "订单数" },
    { value: "active_days", label: "活跃业务日数" },
    { value: "last_business_date", label: "最近消费日" },
    { value: "average_ticket", label: "平均客单" },
  ];

  function createState() {
    return {
      cutoff: "",
      segment: "",
      search: "",
      sortBy: "amount",
      sortOrder: "desc",
      page: 1,
      pageSize: 20,
      total: 0,
      // 每个请求域（overview/customers/detail）独立序号，新请求使旧响应过期。
      requestTokens: { overview: 0, customers: 0, detail: 0 },
      // PIN 短时授权与手机号原值只存内存，不落盘、不进 localStorage。
      pinToken: "",
      pinExpiresAt: 0,
      revealedPhone: "",
      selectedCustomerId: "",
    };
  }

  function segmentLabel(key) {
    for (var index = 0; index < SEGMENTS.length; index += 1) {
      if (SEGMENTS[index].key === key) return SEGMENTS[index].label;
    }
    return key || "";
  }

  function beginRequest(state, scope) {
    var key = scope || "overview";
    state.requestTokens[key] = (state.requestTokens[key] || 0) + 1;
    return state.requestTokens[key];
  }

  function isCurrentRequest(state, scope, token) {
    var key = scope || "overview";
    return token === state.requestTokens[key];
  }

  function invalidateRequests(state) {
    Object.keys(state.requestTokens).forEach(function bump(key) {
      state.requestTokens[key] += 1;
    });
  }

  function buildOverviewQuery(state) {
    return state.cutoff ? "cutoff=" + encodeURIComponent(state.cutoff) : "";
  }

  function buildCustomersQuery(state) {
    var params = [];
    if (state.cutoff) params.push("cutoff=" + encodeURIComponent(state.cutoff));
    if (state.segment) params.push("segment=" + encodeURIComponent(state.segment));
    if (state.search) params.push("search=" + encodeURIComponent(state.search));
    params.push("sort_by=" + encodeURIComponent(state.sortBy));
    params.push("sort_order=" + encodeURIComponent(state.sortOrder));
    params.push("page=" + String(state.page));
    params.push("page_size=" + String(state.pageSize));
    return params.join("&");
  }

  function pageCount(total, pageSize) {
    var size = pageSize > 0 ? pageSize : 1;
    return Math.max(1, Math.ceil((total || 0) / size));
  }

  function setPage(state, page) {
    var target = Number(page);
    if (!isFinite(target) || target < 1) target = 1;
    var last = pageCount(state.total, state.pageSize);
    state.page = Math.min(Math.max(1, Math.floor(target)), last);
    return state.page;
  }

  // 筛选/排序/搜索变化：回到第一页，由调用方重新拉取名单。
  function setFilter(state, patch) {
    if (Object.prototype.hasOwnProperty.call(patch, "segment")) state.segment = patch.segment || "";
    if (Object.prototype.hasOwnProperty.call(patch, "search")) state.search = String(patch.search || "").trim();
    if (Object.prototype.hasOwnProperty.call(patch, "sortBy")) state.sortBy = patch.sortBy || "amount";
    if (Object.prototype.hasOwnProperty.call(patch, "sortOrder")) state.sortOrder = patch.sortOrder === "asc" ? "asc" : "desc";
    state.page = 1;
    return state;
  }

  function clearPinAuthorization(state) {
    state.pinToken = "";
    state.pinExpiresAt = 0;
    state.revealedPhone = "";
    return state;
  }

  // 站点切换：清空名单/详情/PIN 授权/手机号原值，并使全部在途响应过期。
  function applyStationSwitch(state) {
    state.segment = "";
    state.search = "";
    state.sortBy = "amount";
    state.sortOrder = "desc";
    state.page = 1;
    state.total = 0;
    state.selectedCustomerId = "";
    clearPinAuthorization(state);
    invalidateRequests(state);
    return state;
  }

  function applyPinAuthorization(state, token, expiresInSeconds, nowMs) {
    state.pinToken = String(token || "");
    var ttl = Number(expiresInSeconds);
    state.pinExpiresAt = (nowMs || 0) + (isFinite(ttl) && ttl > 0 ? ttl : 0) * 1000;
    return state;
  }

  function isPinAuthorized(state, nowMs) {
    return Boolean(state.pinToken) && state.pinExpiresAt > (nowMs || 0);
  }

  // 手机号默认掩码：前 3 后 4；过短的值不冒险展示，直接给占位。
  function maskPhoneDisplay(phone) {
    var text = String(phone || "").trim();
    if (text.length >= 7) return text.slice(0, 3) + "****" + text.slice(-4);
    return "已保护";
  }

  // 焦点陷阱：在 count 个可聚焦元素内循环，返回下一个应聚焦的下标。
  function nextFocusIndex(currentIndex, count, shiftKey) {
    if (!isFinite(count) || count <= 0) return -1;
    if (shiftKey) return currentIndex <= 0 ? count - 1 : currentIndex - 1;
    return currentIndex >= count - 1 ? 0 : currentIndex + 1;
  }

  // 五类客户卡片视图模型：available=false 的分类给禁用卡与原因，不出名单。
  function segmentCardsModel(customerSegments) {
    return SEGMENTS.map(function toCard(definition) {
      var info = (customerSegments && customerSegments[definition.key]) || {};
      var available = info.available !== false;
      return {
        key: definition.key,
        label: definition.label,
        count: available ? Number(info.count || 0) : 0,
        available: available,
        message: String(info.message || ""),
      };
    });
  }

  root.PetrolAnalyticsUI = {
    SEGMENTS: SEGMENTS,
    SORT_OPTIONS: SORT_OPTIONS,
    createState: createState,
    segmentLabel: segmentLabel,
    beginRequest: beginRequest,
    isCurrentRequest: isCurrentRequest,
    invalidateRequests: invalidateRequests,
    buildOverviewQuery: buildOverviewQuery,
    buildCustomersQuery: buildCustomersQuery,
    pageCount: pageCount,
    setPage: setPage,
    setFilter: setFilter,
    applyStationSwitch: applyStationSwitch,
    applyPinAuthorization: applyPinAuthorization,
    isPinAuthorized: isPinAuthorized,
    clearPinAuthorization: clearPinAuthorization,
    maskPhoneDisplay: maskPhoneDisplay,
    nextFocusIndex: nextFocusIndex,
    segmentCardsModel: segmentCardsModel,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
