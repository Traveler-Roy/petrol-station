import { nextTick } from "vue";
import { navigation } from "../navigation.js";
import { analysisState, analyticsV2, analysisActions } from "../analysis-state.js";
export { analysisState, analyticsV2 };
import { money, el, friendlyErrorMessage, toastError, withButtonLoading, fetchJson } from "./shell.js";
import { PetrolAnalyticsDonut } from "../analytics-donut.js";
import { PetrolAnalyticsToday } from "../analytics-today-summary.js";
import { customerDetail } from "../customer-detail.js";
import { PetrolCustomerLookupResults } from "../customer-lookup-results.js";
import { PetrolCustomerWorkbench } from "../customer-workbench.js";
import { PetrolAnalyticsUI } from "../analytics-ui.js";
import { notify as showToast } from "../notifications.js";
import { PetrolAppBridge } from "../app-context.js";

export const analyticsControllers = { overview: null, customers: null, detail: null };

export function analyticsFactText(value, unit, compactMoney) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (compactMoney && Math.abs(number) >= 10000) {
    return `${(number / 10000).toFixed(number >= 100000 ? 1 : 2).replace(/\.0+$/, "")} 万元`;
  }
  return `${money.format(number)}${unit ? ` ${unit}` : ""}`;
}

export function renderAnalyticsDonut(target, rows, valueKey, unit, secondaryKey, secondaryUnit) {
  if (!target) return;
  const rowsAvailable = Array.isArray(rows) ? rows : [];
  const source = rowsAvailable.filter(row => row[valueKey] !== null && row[valueKey] !== undefined && String(row[valueKey]).trim() !== '' && Number.isFinite(Number(row[valueKey])));
  const partial = source.length !== rowsAvailable.length || source.some(row => row.partial);
  const total = source.reduce((sum, row) => sum + Number(row[valueKey]), 0);
  const colors = unit === "升" ? ["#009f70", "#16ab83", "#0878ed"] : ["#009f70", "#0878ed", "#f08118", "#dc4846", "#079c9c", "#d69b00", "#825ad7"];
  const signed = source.some(row => Number(row[valueKey]) < 0);
  const measure = unit === "升" ? "销量" : "金额";
  const model = {
    empty: !source.length || (!signed && total === 0),
    emptyNote: source.length ? `已填${measure}均为零，暂无占比可显示` : `当前业务日尚无可展示的${measure}`,
    note: [partial ? `未填${measure}未计入。` : "", signed ? "含负值，暂不显示占比。" : ""].join(""),
    total: money.format(total),
    items: source.sort((left, right) => Number(right[valueKey]) - Number(left[valueKey])).map((row, index) => {
      const value = Number(row[valueKey]);
      const secondaryText = secondaryKey ? ` · 优惠前应收 ${analyticsFactText(row[secondaryKey], secondaryUnit, false)}` : "";
      return {
        key: row.channel_id || `${index}-${row.name || "未标记"}`,
        color: colors[index % colors.length],
        name: row.name || "未标记",
        amount: value.toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 2}),
        orders: row.orders ?? "—",
        detail: `${money.format(value)} ${unit}${secondaryText}${row.orders == null ? "" : ` · ${row.orders} 单`}`,
        percent: !signed && total > 0 ? `${(value / total * 100).toFixed(1)}%` : "—",
      };
    }),
  };
  PetrolAnalyticsDonut.render(target.id, model);
}

export function renderAnalyticsToday(payload) {
  if (PetrolAnalyticsToday) PetrolAnalyticsToday.render(payload);
  const breakdowns = payload.fact_breakdowns || {};
  renderAnalyticsDonut(el("analytics-oil-breakdown"), breakdowns.oil, "volume_liters", "升", "receivable_amount", "元");
  renderAnalyticsDonut(el("analytics-payment-chart"), breakdowns.payment, "paid_amount", "元");
}

export function showAnalyticsDashboardTab(value, focus) {
  analysisState.analyticsDashboardTab = PetrolAnalyticsUI.normalizeDashboardTab(value);
  if (focus) nextTick(() => el(`analytics-tab-${analysisState.analyticsDashboardTab}`)?.focus());
}

export function analyticsActiveView() { return ["analytics", "customer-analysis"].includes(navigation.view) ? navigation.view : ""; }

export function analyticsViewIsActive() {
  return Boolean(analyticsActiveView());
}

export function analyticsBeginScope(scope) {
  if (analyticsControllers[scope]) {
    try { analyticsControllers[scope].abort(); } catch { /* 忽略重复中止 */ }
  }
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  analyticsControllers[scope] = controller;
  return {
    token: PetrolAnalyticsUI.beginRequest(analyticsV2, scope),
    options: controller ? { signal: controller.signal } : undefined,
  };
}

export function analyticsAbortAll() {
  Object.keys(analyticsControllers).forEach((scope) => {
    if (analyticsControllers[scope]) {
      try { analyticsControllers[scope].abort(); } catch { /* 忽略重复中止 */ }
      analyticsControllers[scope] = null;
    }
  });
}

export function analyticsIsAbort(error) {
  return Boolean(error && error.name === "AbortError");
}

function setBreakdownStatus(title, note) {
  for (const id of ["analytics-oil-breakdown", "analytics-payment-chart"]) {
    PetrolAnalyticsDonut.setState(id, title, note);
  }
}

export function renderAnalyticsLoading() {
  analysisState.overviewError = "";
  analysisState.analyticsOverviewPayload = null;
  PetrolAnalyticsToday.setLoading();
  setBreakdownStatus("正在加载", "");
  renderCustomerActionTabs(null);
}

export function renderAnalyticsOverviewError(error) {
  analysisState.overviewError = friendlyErrorMessage(error);
  PetrolAnalyticsToday.setError(analysisState.overviewError);
  setBreakdownStatus("加载失败", "请点击重试");
}

export function renderCustomerActionTabs(summary) {
  const target = el("customer-action-tabs");
  if (!target) return;
  const tabItems = PetrolAnalyticsUI.ACTIONS.map((definition) => {
    const info = (summary || {})[definition.key] || {};
    const active = analyticsV2.actionType === definition.key;
    return {
      key: definition.key,
      label: definition.label,
      active,
      unavailable: info.available === false,
      loading: !summary,
      count: !summary ? "—" : info.available === false ? "暂不可判断" : `${Number(info.recommended_count || 0)} 位`,
    };
  });
  PetrolCustomerWorkbench.renderTabs(tabItems);
  const selected = (summary || {})[analyticsV2.actionType] || {};
  analysisState.actionGoal = selected.goal || "";
  analysisState.actionRule = selected.rule || "当前数据不足，暂不能判断该分组。";
}

export function renderAnalyticsOverview(payload) {
  analysisState.analyticsOverviewPayload = payload;
  analyticsV2.cutoff = (payload.data_quality && payload.data_quality.cutoff) || "";
  if (document.querySelector('[data-view="analytics"].active')) {
    renderAnalyticsToday(payload);
  }
  const intelligence = payload.customer_intelligence || {};
  const model = intelligence.model || {};
  const summary = { ...(intelligence.action_summary || {}), __total: Number(model.personal_customer_count || 0) };
  renderCustomerActionTabs(summary);
  analysisState.sampleNote = `最近 ${Number(model.action_window_business_days || 0)} 个有订单业务日：${model.action_window_from || "—"} 至 ${model.action_window_to || "—"}。${model.sample_message || ""}`;
}

export function renderAnalyticsCustomerListMessage(title, note) {
  return PetrolCustomerWorkbench.renderList({ items: [], emptyTitle: title, emptyNote: note || "" });
}

export function renderAnalyticsCustomersLoading() {
  analysisState.analyticsCustomersPayload = null;
  renderAnalyticsCustomerListMessage("正在加载", "客户名单读取中。");
  if (!analyticsV2.selectedCustomerId) renderAnalyticsDetailLoading();
}

export function renderAnalyticsCustomersError(error) {
  PetrolCustomerWorkbench.renderList({ items: [], emptyTitle: "客户名单加载失败", emptyNote: friendlyErrorMessage(error), retryAction: "customers" });
}

export function disposeCustomerDetailVue() { customerDetail.detail = null; }

export function updateCustomerDetailNavigation() { /* Vue binds analyticsV2.mobileDetailOpen. */ }

export function renderAnalyticsCustomers(payload) {
  const list = el("analytics-customer-list");
  if (!list) return;
  const items = Array.isArray(payload.items) ? payload.items : [];
  const summary = payload.summary || {};
  const total = Number(summary.candidate_count == null ? items.length : summary.candidate_count || 0);
  analysisState.analyticsCustomersPayload = payload;
  const emptyTitles = { repurchase: "当前没有复购跟进人选", maintain: "当前没有重点维护人选", churn: "当前没有流失预警人选" };
  const listModel = {
    items: items.map((item) => ({
      customerId: item.customer_key || item.customer_id,
      selected: analyticsV2.selectedCustomerId === (item.customer_key || item.customer_id),
      identity: item.customer_id || "未命名客户",
      phone: maskCustomerPhone(item.phone) || "手机号未记录",
      tags: (item.fact_tag_labels || []).slice(0, 2).join(" · ") || item.rfm_segment_label || "分群待判断",
      lastVisit: `最近到站 ${item.last_business_date || "—"}`,
      total: `累计 ${Number(item.orders || 0)} 次 · ${money.format(Number(item.fuel_paid_amount || 0))} 元`,
    })),
    settled: true,
    emptyTitle: summary.available === false ? "流失预警暂不可判断" : emptyTitles[analyticsV2.actionType],
    emptyNote: summary.message || `本组候选 ${total} 位，当前推荐 ${items.length} 位。`,
  };
  PetrolCustomerWorkbench.renderList(listModel);
  updateCustomerDetailNavigation(items);
}

export function loadAnalyticsCustomers() {
  renderAnalyticsCustomersLoading();
  const scope = analyticsBeginScope("customers");
  if (!analyticsV2.actionType) {
    renderAnalyticsCustomerListMessage("暂无推荐分组", "当前没有可用的推荐名单。");
    return;
  }
  fetchJson(`/api/analytics/customer-actions?${PetrolAnalyticsUI.buildActionQuery(analyticsV2)}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "customers", scope.token)) return;
      const items = Array.isArray(payload.items) ? payload.items : [];
      if (!items.length && !analyticsV2.selectedCustomerId) {
        Object.assign(customerDetail, { detail: null, title: "当前分组暂无推荐", note: "可切换其他推荐分组，或查询指定客户。" });
      }
      let selectedDefaultCustomer = false;
      if (items.length && !analyticsV2.selectedCustomerId) {
        PetrolAnalyticsUI.selectCustomer(analyticsV2, items[0].customer_key || items[0].customer_id);
        analyticsV2.mobileDetailOpen = false;
        selectedDefaultCustomer = true;
      }
      renderAnalyticsCustomers(payload);
      if (selectedDefaultCustomer) loadAnalyticsCustomerDetail(analyticsV2.selectedCustomerId);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "customers", scope.token)) return;
      renderAnalyticsCustomersError(error);
    });
}

export function renderCustomerLookupRows(target, items, emptyMessage, onSelect) {
  const selectable = typeof onSelect === "function";
  const model = {
    emptyMessage,
    onSelect: selectable ? onSelect : null,
    items: (Array.isArray(items) ? items : []).map((item, index) => ({
      key: `${item.customer_key || item.customer_id || item.phone || "customer"}-${index}`,
      customerId: item.customer_key || item.customer_id || "",
      selectable: selectable && Boolean(item.customer_id),
      identity: item.customer_id || maskCustomerPhone(item.phone) || "未命名客户",
      contact: maskCustomerPhone(item.phone) || "手机号未记录",
      facts: `最近到站 ${item.last_business_date || "—"} · 累计 ${Number(item.orders || 0)} 次 · ${money.format(Number(item.fuel_paid_amount || 0))} 元`,
    })),
  };
  PetrolCustomerLookupResults.render(target.id, model);
}

export function clearCustomerLookupRows() {
  const target = el("customer-lookup-results");
  if (!target) return;
  PetrolCustomerLookupResults.clear(target.id);
}

export function setCustomerLookupError(message) { analysisState.lookupError = message || ""; }

export function openCustomerLookup() {
  PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  analysisState.lookupOpen = true;
  analysisState.lookupOpen = true;
  setCustomerLookupError("");
  analysisState.lookupStatus = "输入客户编号、手机号、卡号或车牌后查询。";
  clearCustomerLookupRows();
  analysisState.lookupQuery = "";
  nextTick(() => el("customer-lookup-input")?.focus());
}

export function closeCustomerLookup() {
  PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  analysisState.lookupOpen = false;
  analysisState.lookupOpen = false;
  if (el("customer-phone-lookup-open")) el("customer-phone-lookup-open").focus();
}

export function loadCustomerLookup() {
  const target = el("customer-lookup-results");
  const query = analysisState.lookupQuery.trim();
  setCustomerLookupError("");
  clearCustomerLookupRows();
  if (!query) {
    setCustomerLookupError("请输入客户编号、手机号、卡号或车牌。");
    analysisState.lookupStatus = "尚未查询。";
    return;
  }
  if (!target) return;
  analysisState.lookupStatus = "正在查询客户…";
  const token = PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  const queryState = { ...analyticsV2, searchQuery: query };
  fetchJson(`/api/analytics/customer-search?${PetrolAnalyticsUI.buildSearchQuery(queryState)}`).then((payload) => {
    const panel = el("customer-lookup-panel");
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "search", token) || !analysisState.lookupOpen) return;
    const items = Array.isArray(payload.items) ? payload.items : [];
    const total = Number.isFinite(Number(payload.total)) ? Number(payload.total) : items.length;
    analysisState.lookupStatus = total
      ? `找到 ${total} 位匹配客户`
      : "没有找到匹配的客户";
    renderCustomerLookupRows(target, items, "没有找到匹配的客户", openCustomerDetailFromLookup);
  }).catch((error) => {
    const panel = el("customer-lookup-panel");
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "search", token) || !analysisState.lookupOpen) return;
    analysisState.lookupStatus = "客户查询失败";
    setCustomerLookupError(friendlyErrorMessage(error));
    renderCustomerLookupRows(target, [], "查询未完成，请稍后重试");
  });
}

export function openCustomerDetailFromLookup(customerId) {
  if (!customerId) return;
  closeCustomerLookup();
  const focusDetail = () => focusCustomerDetailPane();
  const pending = selectAnalyticsCustomer(customerId);
  if (pending && typeof pending.then === "function") pending.then(focusDetail, focusDetail);
  else focusDetail();
}

export function focusCustomerDetailPane() {
  const pane = el("customer-detail-pane");
  if (!pane || typeof pane.focus !== "function") return;
  pane.focus();
}

export function closeCustomerPlatformAccounts() {
  analysisState.platformOpen = false;
  analysisState.platformOpen = false;
  if (el("customer-platform-entry")) el("customer-platform-entry").focus();
}

export function loadCustomerPlatformAccounts() {
  const panel = el("customer-platform-panel"); const backdrop = el("customer-platform-backdrop"); const target = el("customer-platform-list");
  if (!panel || !target) return;
  analysisState.platformOpen = true;
  renderCustomerLookupRows(target, [], "正在读取…");
  nextTick(() => el("customer-platform-close")?.focus());
  const token = PetrolAnalyticsUI.beginRequest(analyticsV2, "platform");
  fetchJson(`/api/analytics/customers?account_type=platform&page_size=20${analyticsV2.cutoff ? `&cutoff=${encodeURIComponent(analyticsV2.cutoff)}` : ""}`).then((payload) => {
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "platform", token)) return;
    renderCustomerLookupRows(target, payload.items || [], "没有识别到疑似平台账户");
  }).catch((error) => {
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "platform", token)) return;
    renderCustomerLookupRows(target, [], friendlyErrorMessage(error));
  });
}

export function loadAnalyticsOverview(onLoaded) {
  const view=analyticsActiveView();
  const businessDate=view==='analytics'?(PetrolAppBridge.getBusinessDate?.()||''):'';
  analyticsV2.cutoff = businessDate;
  renderAnalyticsLoading();
  const scope = analyticsBeginScope("overview");
  const current=()=>PetrolAnalyticsUI.isCurrentRequest(analyticsV2,"overview",scope.token)
    && analyticsActiveView()===view
    && (view!=='analytics'||businessDate===(PetrolAppBridge.getBusinessDate?.()||''));
  if(view==='analytics'&&!businessDate){renderAnalyticsOverviewError(new Error('请先选择业务日。'));return;}
  const query = businessDate ? `business_date=${encodeURIComponent(businessDate)}` : PetrolAnalyticsUI.buildOverviewQuery(analyticsV2);
  return fetchJson(`/api/analytics/overview${query ? `?${query}` : ""}`, scope.options)
    .then((payload) => {
      if (!current()) return;
      renderAnalyticsOverview(payload);
      if (typeof onLoaded === "function") onLoaded(payload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!current()) return;
      renderAnalyticsOverviewError(error);
      analysisState.sampleNote = "客户分析范围读取失败，请重试。";
    });
}

export function loadAnalyticsDashboard() {
  if (!document.querySelector('[data-view="analytics"]')) return;
  showAnalyticsDashboardTab(analysisState.analyticsDashboardTab, false);
  loadAnalyticsOverview();
}

export function loadCustomerAnalysisView() {
  if (!document.querySelector('[data-view="customer-analysis"]')) return;
  PetrolAnalyticsUI.setAction(analyticsV2, "");
  PetrolAnalyticsUI.beginRequest(analyticsV2, "customers");
  renderAnalyticsCustomersLoading();
  loadAnalyticsOverview((payload) => {
    const summary = { ...(payload.customer_intelligence?.action_summary || {}), __total: Number(payload.customer_intelligence?.model?.personal_customer_count || 0) };
    analyticsV2.actionType = PetrolAnalyticsUI.selectDefaultAction(summary);
    renderCustomerActionTabs(summary);
    loadAnalyticsCustomers();
  });
}

export function closeCustomerOperationDialog() {
  analysisState.operationOpen = false;
  analysisState.operationOpen = false;
}

export function openCustomerOperationDialog(action) {
  if (!analyticsV2.selectedCustomerId) {
    showToast("warning", "请先选择一位客户。");
    return;
  }
  const labels = { followup: "记录跟进", reminder: "设置提醒", postpone: "暂缓跟进" };
  const title = labels[action];
  if (!title) return;
  Object.assign(analysisState, { operationAction: action, operationTitle: title, operationNote: "", operationReminder: "", operationOpen: true,
    operationNoteLabel: action === "postpone" ? "暂缓原因" : (action === "reminder" ? "提醒备注（可选）" : "跟进内容") });
  nextTick(() => (action === "reminder" ? el("customer-operation-reminder") : el("customer-operation-note"))?.focus());
}

export async function saveCustomerOperation(event) {
  event.preventDefault();
  if (analysisState.operationBusy) return;
  const action = analysisState.operationAction;
  analysisState.operationBusy = true;
  try {
    await fetchJson(`/api/analytics/customers/${encodeURIComponent(analyticsV2.selectedCustomerId)}/followups`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_type: action, note: analysisState.operationNote, reminder_at: analysisState.operationReminder }),
    });
    closeCustomerOperationDialog();
    showToast("success", `${{ followup: "跟进记录", reminder: "提醒", postpone: "暂缓状态" }[action]}已保存。`);
    await loadAnalyticsCustomerDetail(analyticsV2.selectedCustomerId);
    loadAnalyticsCustomers();
  } catch (error) {
    toastError("保存失败：", error);
  } finally { analysisState.operationBusy = false; }
}

export function renderAnalyticsDetailLoading(customerId) {
  Object.assign(customerDetail, { detail: null, title: "正在加载客户详情", note: "读取该客户的消费、偏好与标签依据。" });
}

export function maskCustomerPhone(value) {
  const text = String(value || "").trim();
  return /^\d{11}$/.test(text) ? `${text.slice(0, 3)}****${text.slice(-4)}` : text;
}

export function renderAnalyticsCustomerDetail(detail) { customerDetail.detail = detail; }

export function loadAnalyticsCustomerDetail(customerId) {
  if (!customerId) return;
  renderAnalyticsDetailLoading(customerId);
  const detailPane = el("customer-detail-pane");
  if (detailPane) detailPane.scrollTop = 0;
  const scope = analyticsBeginScope("detail");
  const query = analyticsV2.cutoff ? `?cutoff=${encodeURIComponent(analyticsV2.cutoff)}` : "";
  return fetchJson(`/api/analytics/customers/${encodeURIComponent(customerId)}${query}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "detail", scope.token)) return;
      if ((payload.customer_key || payload.customer_id) !== analyticsV2.selectedCustomerId) return;
      PetrolAnalyticsUI.markCustomerViewed(analyticsV2, payload.customer_key || payload.customer_id);
      renderAnalyticsCustomerDetail(payload);
      if (analysisState.analyticsCustomersPayload) renderAnalyticsCustomers(analysisState.analyticsCustomersPayload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "detail", scope.token)) return;
      Object.assign(customerDetail, { detail: null, title: "客户详情加载失败", note: friendlyErrorMessage(error) });
    });
}

export function selectAnalyticsCustomer(customerId) {
  if (!customerId || customerId === analyticsV2.selectedCustomerId && analyticsV2.mobileDetailOpen) return;
  PetrolAnalyticsUI.selectCustomer(analyticsV2, customerId);
  if (analysisState.analyticsCustomersPayload) renderAnalyticsCustomers(analysisState.analyticsCustomersPayload);
  const selectedRow = Array.from(document.querySelectorAll("[data-analytics-customer-id]")).find((node) => node.dataset.analyticsCustomerId === String(customerId));
  if (selectedRow) selectedRow.scrollIntoView({ block: "nearest" });
  return loadAnalyticsCustomerDetail(customerId);
}

export function resetAnalyticsForStationSwitch() {
  analyticsAbortAll();
  PetrolAnalyticsUI.applyStationSwitch(analyticsV2);
  analysisState.analyticsCustomersPayload = null;
  analysisState.analyticsOverviewPayload = null;
  analysisState.analyticsDashboardTab = "today";
  if (analysisState.analyticsSearchTimer) {
    clearTimeout(analysisState.analyticsSearchTimer);
    analysisState.analyticsSearchTimer = null;
  }
  const search = el("customer-lookup-input");
  analysisState.lookupQuery = "";
  clearCustomerLookupRows();
  analysisState.lookupOpen = false;
  analysisState.lookupOpen = false;
  analysisState.platformOpen = false;
  analysisState.platformOpen = false;
  PetrolCustomerLookupResults.clear("customer-platform-list");
  closeCustomerOperationDialog();
  renderAnalyticsLoading();
  renderAnalyticsCustomerListMessage("站点已切换", "客户名单已清空，正在读取新站点数据。");
}

Object.assign(analysisActions, {
  reloadOverview: loadAnalyticsOverview,
  reloadCustomers: loadCustomerAnalysisView,
  showAnalyticsDashboardTab, openCustomerLookup, closeCustomerLookup, loadCustomerLookup,
  loadCustomerPlatformAccounts, closeCustomerPlatformAccounts, closeCustomerOperationDialog, saveCustomerOperation,
  moveCustomer(event) {
    if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const id = PetrolAnalyticsUI.adjacentCustomerId(analysisState.analyticsCustomersPayload?.items || [], analyticsV2.selectedCustomerId, event.key === "ArrowUp" ? -1 : 1);
    if (id) selectAnalyticsCustomer(id);
  },
  tabKey(event) {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault(); showAnalyticsDashboardTab(PetrolAnalyticsUI.nextDashboardTab(analysisState.analyticsDashboardTab, event.key), true);
  },
});
