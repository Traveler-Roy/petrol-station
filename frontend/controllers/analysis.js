import { nextTick } from "vue";
import { navigation } from "../navigation.js";
import { analysisState, analyticsV2, analysisActions } from "../analysis-state.js";
export { analysisState, analyticsV2 };
import { money, palette, el, friendlyErrorMessage, toastError, withButtonLoading, fetchJson } from "./shell.js";
import { PetrolAnalyticsDonut } from "../analytics-donut.js";
import { PetrolAnalyticsMonthlyChart } from "../analytics-monthly-chart.js";
import { PetrolAnalyticsQualityPanel } from "../analytics-quality-panel.js";
import { PetrolAnalyticsRolling } from "../analytics-rolling-summary.js";
import { PetrolAnalyticsSelectionSummary } from "../analytics-selection-summary.js";
import { PetrolAnalyticsTemporaryObservation } from "../analytics-temporary-observation.js";
import { PetrolAnalyticsToday } from "../analytics-today-summary.js";
import { PetrolAnalyticsTrendChart } from "../analytics-trend-chart.js";
import { PetrolAnalyticsTrendDetails } from "../analytics-trend-details.js";
import { customerDetail } from "../customer-detail.js";
import { PetrolCustomerLookupResults } from "../customer-lookup-results.js";
import { PetrolCustomerWorkbench } from "../customer-workbench.js";
import { PetrolAnalyticsUI } from "../analytics-ui.js";
import { notify as showToast } from "../notifications.js";
import { PetrolAppBridge } from "../app-context.js";

export const analyticsControllers = { overview: null, customers: null, detail: null };

export const ANALYTICS_METRIC_LABELS = {
  paid_amount: { label: "销售结算", unit: "元" },
  fuel_paid_amount: { label: "油品销售结算", unit: "元" },
  fuel_order_count: { label: "油品订单数", unit: "单" },
  orders: { label: "订单数", unit: "单" },
  volume_liters: { label: "加油量", unit: "升" },
  average_ticket: { label: "平均客单", unit: "元" },
  average_volume_per_order: { label: "平均每单升数", unit: "升" },
  fuel_gross_amount: { label: "挂牌金额", unit: "元" },
  discount_amount: { label: "优惠金额", unit: "元" },
  discount_rate: { label: "优惠率", unit: "" },
  recharge_amount: { label: "充值本金", unit: "元" },
  store_amount: { label: "非油品销售结算", unit: "元" },
  repeat_customer_count: { label: "复购客户数", unit: "人" },
};

export const ANALYTICS_TREND_METRICS = {
  paid_amount: { label: "销售结算", unit: "元" },
  volume_liters: { label: "销量", unit: "升" },
  fuel_order_count: { label: "订单", unit: "笔" },
};

export function analyticsMetricText(key, value) {
  const meta = ANALYTICS_METRIC_LABELS[key] || { unit: "" };
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  if (key === "discount_rate") return `${(Number(value) * 100).toFixed(2)}%`;
  return `${money.format(Number(value))}${meta.unit ? ` ${meta.unit}` : ""}`;
}

export function analyticsFactText(value, unit, compactMoney) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (compactMoney && Math.abs(number) >= 10000) {
    return `${(number / 10000).toFixed(number >= 100000 ? 1 : 2).replace(/\.0+$/, "")} 万元`;
  }
  return `${money.format(number)}${unit ? ` ${unit}` : ""}`;
}

export function analyticsShortDate(value) {
  const parts = String(value || "").split("-");
  return parts.length === 3 ? `${Number(parts[1])}/${Number(parts[2])}` : String(value || "");
}

export function renderAnalyticsTrend(target, series, key) {
  if (!target) return;
  const rows = (Array.isArray(series) ? series : []).filter(row => row[key] !== null && row[key] !== undefined && row[key] !== '' && Number.isFinite(Number(row[key])));
  const meta = ANALYTICS_TREND_METRICS[key] || ANALYTICS_TREND_METRICS.paid_amount;
  const values = rows.map((row) => Number(row[key] || 0));
  const maximum = Math.max(...values, 1);
  const minimum = Math.min(...values);
  const average = values.reduce((total, value) => total + value, 0) / Math.max(values.length, 1);
  const trendModel = {
    empty: !rows.length,
    unit: meta.unit,
    average: money.format(average),
    averageBottom: Math.max(4, Math.min(96, (average / maximum) * 100)),
    ticks: [maximum, maximum * 0.75, maximum * 0.5, maximum * 0.25, 0].map((value) => money.format(value)),
    ariaLabel: rows.length ? `${meta.label}最近业务日柱状图，单位${meta.unit}` : "暂无趋势",
    items: rows.map((row) => {
      const value = Number(row[key] || 0);
      const marker = value === maximum ? "最高" : (value === minimum ? "最低" : "");
      const shortDate = analyticsShortDate(row.business_date);
      return {
        businessDate: row.business_date,
        selected: row.business_date === analysisState.analyticsSelectedTrendDate,
        height: Math.max(value > 0 ? 10 : 2, Math.round((value / maximum) * 100)),
        value: money.format(value),
        shortDate,
        marker,
        markerClass: value === maximum ? "high" : "low",
        title: `${shortDate}：${money.format(value)} ${meta.unit}，点击查看当日统计`,
      };
    }),
  };
  PetrolAnalyticsTrendChart.render(trendModel);
}

export function renderAnalyticsTrendSelection(businessDate) {
  const target = el("analytics-trend-selection");
  if (!target) return;
  const rows = analysisState.analyticsOverviewPayload && Array.isArray(analysisState.analyticsOverviewPayload.daily_series)
    ? analysisState.analyticsOverviewPayload.daily_series
    : [];
  const row = rows.find((item) => item.business_date === businessDate);
  const model = row ? {
    empty: false,
    title: row.business_date,
    items: [
      `实收 ${analyticsFactText(row.paid_amount, "元", false)}`,
      `销量 ${analyticsFactText(row.volume_liters, "升", false)}`,
      `订单 ${analyticsFactText(row.fuel_order_count, "笔", false)}`,
    ],
  } : { empty: true, emptyText: "点击柱状图查看该业务日统计", title: "", items: [] };
  PetrolAnalyticsSelectionSummary.render("analytics-trend-selection", model);
}

export function analyticsCollapsedRankRows(rows, valueKey, expanded, limit) {
  const items = Array.isArray(rows) ? rows.slice() : [];
  if (expanded || items.length <= limit) return items;
  const visible = items.slice(0, limit);
  const remaining = items.slice(limit);
  const other = { name: "其他", orders: 0 };
  other[valueKey] = 0;
  remaining.forEach((row) => {
    other[valueKey] += Number(row[valueKey] || 0);
    other.orders += Number(row.orders || 0);
  });
  visible.push(other);
  return visible;
}

export function renderAnalyticsDonut(target, rows, valueKey, unit, secondaryKey, secondaryUnit) {
  if (!target) return;
  const rowsAvailable = Array.isArray(rows) ? rows : [];
  const source = rowsAvailable.filter(row => row[valueKey] !== null && row[valueKey] !== undefined && String(row[valueKey]).trim() !== '' && Number.isFinite(Number(row[valueKey])) && Number(row[valueKey]) >= 0);
  const partial = source.length !== rowsAvailable.length || source.some(row => row.partial);
  const total = source.reduce((sum, row) => sum + Number(row[valueKey]), 0);
  const radius = 78;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  const slices = source.map((row, index) => {
    const value = Number(row[valueKey] || 0);
    const length = total ? value / total * circumference : 0;
    const slice = {
      key: row.channel_id || `${index}-${row.name || "未标记"}`,
      color: palette[index % palette.length],
      dasharray: `${Math.max(0, length - 1)} ${circumference}`,
      dashoffset: String(-offset),
    };
    offset += length;
    return slice;
  });
  const model = {
    empty: !source.length || total <= 0,
    emptyNote: source.length ? "已有金额均为零，暂无占比可显示" : "当前业务日尚无可展示的金额",
    note: partial ? "按已有金额计算占比，未填金额未计入；补录保存后自动更新。" : "",
    unit,
    total: money.format(total),
    ariaLabel: `总计 ${money.format(total)} ${unit} 的构成环形图`,
    slices,
    items: source.map((row, index) => {
      const value = Number(row[valueKey] || 0);
      const secondaryText = secondaryKey ? ` · ${secondaryKey === "receivable_amount" ? "优惠前应收 " : ""}${analyticsFactText(row[secondaryKey], secondaryUnit, false)}` : "";
      return {
        key: row.channel_id || `${index}-${row.name || "未标记"}`,
        color: palette[index % palette.length],
        name: row.name || "未标记",
        detail: `${money.format(value)} ${unit}${secondaryText}${row.orders === undefined || row.orders === null ? '' : ` · ${Number(row.orders)} 单`}`,
        percent: `${(value / total * 100).toFixed(1)}%`,
      };
    }),
  };
  PetrolAnalyticsDonut.render(target.id, model);
}

export function analyticsChangeText(entry) {
  if (!entry || entry.absolute_change === null || entry.absolute_change === undefined) return "无上期数据";
  const relative = entry.relative_change;
  if (relative === null || relative === undefined) return "较前 30 日 —";
  const percent = Number(relative) * 100;
  return `较前 30 日 ${percent > 0 ? "+" : ""}${percent.toFixed(1)}%`;
}

export function renderAnalyticsToday(payload) {
  // Vue owns the read-only current-day summary. The native page still owns the
  // overview request, business rules, and all chart interactions below.
  if (PetrolAnalyticsToday) PetrolAnalyticsToday.render(payload);
  const breakdowns = payload.fact_breakdowns || {};
  const oilTotal = (breakdowns.oil || []).reduce((sum, row) => sum + Number(row.volume_liters || 0), 0);
  const paymentTotal = (breakdowns.payment || []).reduce((sum, row) => sum + Number(row.paid_amount || 0), 0);
  analysisState.oilTotal = breakdowns.oil?.length && breakdowns.oil.every(row => row.volume_liters !== null && row.volume_liters !== undefined) ? `${money.format(oilTotal)} 升` : '—';
  analysisState.paymentTotal = breakdowns.payment?.length && breakdowns.payment.some(row => row.paid_amount !== null && row.paid_amount !== undefined) ? `${money.format(paymentTotal)} 元` : '—';
  renderAnalyticsDonut(el("analytics-oil-breakdown"), breakdowns.oil, "volume_liters", "升", "receivable_amount", "元");
  renderAnalyticsDonut(el("analytics-payment-chart"), breakdowns.payment, "paid_amount", "元");
}

export function renderAnalyticsRollingOverview(payload) {
  // Vue owns this read-only rollup; the native page still owns the overview
  // request and the selectable 7-day / monthly charts that follow it.
  if (PetrolAnalyticsRolling) PetrolAnalyticsRolling.render(payload);
}

export function analyticsMonthLabel(value) {
  const parts = String(value || "").split("-");
  return parts.length === 2 ? `${Number(parts[1])}月` : String(value || "");
}

export function renderAnalyticsMonthlySelection(month) {
  const target = el("analytics-monthly-selection");
  const rows = analysisState.analyticsOverviewPayload && Array.isArray(analysisState.analyticsOverviewPayload.monthly_series) ? analysisState.analyticsOverviewPayload.monthly_series : [];
  const row = rows.find((item) => item.month === month && item.has_data);
  if (!target) return;
  const model = row ? {
    empty: false,
    title: row.month,
    items: [
      `实收 ${analyticsFactText(row.paid_amount, "元", true)}`,
      `销量 ${analyticsFactText(row.volume_liters, "升", false)}`,
      `订单 ${analyticsFactText(row.fuel_order_count, "笔", false)}`,
      `${Number(row.business_day_count || 0)} 个业务日`,
    ],
  } : { empty: true, emptyText: "点击月份查看该月统计；断点表示该月没有业务数据", title: "", items: [] };
  PetrolAnalyticsSelectionSummary.render("analytics-monthly-selection", model);
}

export function renderAnalyticsMonthlyTrend(payload) {
  const target = el("analytics-monthly-chart");
  if (!target) return;
  const rows = Array.isArray(payload.monthly_series) ? payload.monthly_series : [];
  const hasValue = row => row.has_data && row[analysisState.analyticsMonthlyMetric] !== null && row[analysisState.analyticsMonthlyMetric] !== undefined && Number.isFinite(Number(row[analysisState.analyticsMonthlyMetric]));
  const valid = rows.filter(hasValue);
  const meta = ANALYTICS_TREND_METRICS[analysisState.analyticsMonthlyMetric] || ANALYTICS_TREND_METRICS.paid_amount;
  const maximum = Math.max(...valid.map((row) => Number(row[analysisState.analyticsMonthlyMetric])), 1);
  const points = rows.map((row, index) => ({
    row,
    x: 35 + index * (1030 / Math.max(rows.length - 1, 1)),
    y: hasValue(row) ? 235 - Number(row[analysisState.analyticsMonthlyMetric]) / maximum * 190 : null,
  }));
  let path = "";
  let drawing = false;
  points.forEach((point) => {
    if (point.y === null) { drawing = false; return; }
    path += `${drawing ? " L" : " M"} ${point.x.toFixed(1)} ${point.y.toFixed(1)}`;
    drawing = true;
  });
  const monthlyModel = {
    empty: !valid.length,
    unit: meta.unit,
    ariaLabel: `最近 12 个月${meta.label}趋势，单位${meta.unit}`,
    path: path.trim(),
    points: points.map((point) => ({ month: point.row.month, x: point.x.toFixed(1), y: point.y === null ? "" : point.y.toFixed(1), hasData: point.y !== null, selected: point.row.month === analysisState.analyticsSelectedMonth })),
    labels: points.map((point) => ({
      month: point.row.month,
      label: analyticsMonthLabel(point.row.month),
      hasData: point.y !== null,
      selected: point.row.month === analysisState.analyticsSelectedMonth,
      title: point.y !== null ? `${point.row.month}：${money.format(Number(point.row[analysisState.analyticsMonthlyMetric]))} ${meta.unit}` : "缺少完整确认资料",
    })),
  };
  PetrolAnalyticsMonthlyChart.render(monthlyModel);
  renderAnalyticsMonthlySelection(analysisState.analyticsSelectedMonth);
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

export function analyticsSetState(target, baseClass, stateClass, title, note) {
  if (!target) return;
  if (target.id === "analytics-trend-chart") PetrolAnalyticsTrendChart.setState(title, note);
  if (target.id === "analytics-monthly-chart") PetrolAnalyticsMonthlyChart.setState(title, note);
  if (["analytics-oil-breakdown", "analytics-payment-chart"].includes(target.id)) PetrolAnalyticsDonut.setState(target.id, title, note);
}

export function renderAnalyticsLoading() {
  analysisState.analyticsOverviewPayload = null;
  analysisState.structureDate = '—';
  if (PetrolAnalyticsToday) PetrolAnalyticsToday.setLoading();
  if (PetrolAnalyticsRolling) PetrolAnalyticsRolling.setLoading();
  if (PetrolAnalyticsTrendDetails) PetrolAnalyticsTrendDetails.setLoading();
  if (PetrolAnalyticsQualityPanel) PetrolAnalyticsQualityPanel.setLoading();
  analysisState.scopeText = "分析范围：正在读取";
  analysisState.scopeStatus = "正在加载";
  analysisState.oilTotal = analysisState.paymentTotal = "—";
  analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "正在加载", "");
  renderAnalyticsTrendSelection("");
  renderAnalyticsMonthlySelection("");
  renderCustomerActionTabs(null);
}

export function renderAnalyticsOverviewError(error) {
  if (PetrolAnalyticsToday) PetrolAnalyticsToday.setError(friendlyErrorMessage(error));
  if (PetrolAnalyticsRolling) PetrolAnalyticsRolling.setError(friendlyErrorMessage(error));
  if (PetrolAnalyticsTrendDetails) PetrolAnalyticsTrendDetails.setError(friendlyErrorMessage(error));
  if (PetrolAnalyticsQualityPanel) PetrolAnalyticsQualityPanel.setError(friendlyErrorMessage(error));
  analysisState.scopeStatus = "加载失败";
  analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-rolling-kpis"), "analytics-rolling-kpi-grid", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "加载失败", "请点击重试");
}

export function renderAnalyticsQuality(payload) {
  const quality = payload.data_quality || {};
  const recentDates = Array.isArray(quality.recent_dates) ? quality.recent_dates : [];
  if (el("analytics-scope-text")) {
    analysisState.scopeText = `分析范围：最近 ${recentDates.length} 个有订单业务日 · 截至 ${quality.cutoff || "—"}`;
  }
  if (el("analytics-scope-status")) {
    const recentMissing = Number(quality.recent_missing_count || 0);
    analysisState.scopeStatus = recentMissing
      ? `${recentDates.length} 个业务日 · 缺失 ${recentMissing} 天`
      : `${recentDates.length} 个业务日 · 无缺失`;
    analysisState.scopeWarning = recentMissing > 0;
  }
  if (!quality.confirmed_day_count) {
    if (PetrolAnalyticsToday) PetrolAnalyticsToday.render(payload);
    if (PetrolAnalyticsRolling) PetrolAnalyticsRolling.render(payload);
    if (PetrolAnalyticsQualityPanel) PetrolAnalyticsQualityPanel.render({ hasData: false, attentionItems: [] });
    return;
  }
  const qualityItems = [
    ["截止业务日", quality.cutoff || "—"],
    ["纳入统计业务日", `${quality.confirmed_day_count} 天`],
    ["统计口径", "有订单即纳入"],
    ["近期自然日跨度", `${Number(quality.recent_natural_span_days || 0)} 天`],
    ["近期缺失业务日", `${Number(quality.recent_missing_count || 0)} 天`],
    ["客户识别覆盖率", quality.identified_coverage_rate == null ? "—" : `${(Number(quality.identified_coverage_rate) * 100).toFixed(2)}%`],
  ];
  const attentionItems = [
      ["统计范围", "有订单即纳入", ""],
      ["近期缺失业务日", Number(quality.recent_missing_count || 0), "天"],
      ["区间对比", quality.sample_sufficient ? "可用" : "数据不足", ""],
    ].map(([label, value, unit]) => ({ label, value: `${value}${unit}`, warning: (typeof value === "number" && value > 0) || value === "数据不足" }));
  if (PetrolAnalyticsQualityPanel) PetrolAnalyticsQualityPanel.render({
    hasData: true,
    qualityItems: qualityItems.map(([label, value]) => ({ label, value })),
    attentionItems,
    missingDates: (quality.recent_missing_dates || []).join("、"),
    sampleWarning: !quality.sample_sufficient,
  });
}

export function renderAnalyticsSummary(payload) {
  const quality = payload.data_quality || {};
  const currentDate = payload.current_business_date || quality.cutoff || "—";
  analysisState.structureDate = `${currentDate} 数据`;
  renderAnalyticsToday(payload);
  renderAnalyticsRollingOverview(payload);
  if (!quality.confirmed_day_count) {
    renderAnalyticsTrendDetails(payload);
    analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "暂无数据", "请先导入订单明细");
    return;
  }
  renderAnalyticsMonthlyTrend(payload);
  const summary = payload.recent_summary || {};

  renderAnalyticsTrend(el("analytics-trend-chart"), payload.daily_series, analysisState.analyticsActiveMetric);
  renderAnalyticsTrendSelection(analysisState.analyticsSelectedTrendDate);

  renderAnalyticsTrendDetails(payload);

  const breakdowns = payload.fact_breakdowns || {};
  const oilTotal = (breakdowns.oil || []).reduce((sum, row) => sum + Number(row.volume_liters || 0), 0);
  const paymentTotal = (breakdowns.payment || []).reduce((sum, row) => sum + Number(row.paid_amount || 0), 0);
  analysisState.oilTotal = breakdowns.oil?.length && breakdowns.oil.every(row => row.volume_liters !== null && row.volume_liters !== undefined) ? `${money.format(oilTotal)} 升` : "—";
  analysisState.paymentTotal = breakdowns.payment?.length && breakdowns.payment.some(row => row.paid_amount !== null && row.paid_amount !== undefined) ? `${money.format(paymentTotal)} 元` : "—";
  renderAnalyticsDonut(el("analytics-oil-breakdown"), breakdowns.oil, "volume_liters", "升", "receivable_amount", "元");
  renderAnalyticsDonut(el("analytics-payment-chart"), breakdowns.payment, "paid_amount", "元");

}

export function renderAnalyticsComparison(payload) {
  renderAnalyticsTrendDetails(payload);
}

export function analyticsTrendSummaryItems(summary) {
  return ["paid_amount", "fuel_paid_amount", "recharge_amount", "store_amount", "discount_amount", "average_ticket"].map((key) => ({
    label: ANALYTICS_METRIC_LABELS[key].label,
    value: analyticsMetricText(key, summary[key]),
  }));
}

export function renderAnalyticsTrendDetails(payload) {
  if (!PetrolAnalyticsTrendDetails) return;
  const quality = payload.data_quality || {};
  const comparison = payload.comparison || {};
  const summaryItems = quality.confirmed_day_count ? analyticsTrendSummaryItems(payload.recent_summary || {}) : [];
  const comparisonNote = `最近 ${(quality.recent_dates || []).length} 个 vs 此前 ${(quality.previous_dates || []).length} 个有订单业务日`;
  if (!quality.sample_sufficient) {
    PetrolAnalyticsTrendDetails.render({
      summaryItems,
      summaryNote: quality.confirmed_day_count ? "当前数据不足以判断区间变化" : "请先导入订单明细",
      comparisonTitle: "暂不计算区间对比",
      comparisonNote: "至少需要 14 个有订单业务日。",
      comparisonItems: [],
    });
    return;
  }
  const keys = Object.keys(ANALYTICS_METRIC_LABELS).filter((key) => comparison[key]);
  if (!keys.length) {
    PetrolAnalyticsTrendDetails.render({ summaryItems, comparisonTitle: "暂无可对比数据", comparisonNote: "需要至少一个有订单业务日。", comparisonItems: [] });
    return;
  }
  const comparisonItems = keys.map((key) => {
    const meta = ANALYTICS_METRIC_LABELS[key];
    const change = comparison[key] || {};
    let changeText = "—";
    if (change.absolute_change !== null && change.absolute_change !== undefined) {
      const absolute = key === "discount_rate" ? `${(Number(change.absolute_change) * 100).toFixed(2)} 个百分点` : `${money.format(Number(change.absolute_change))} ${meta.unit}`.trim();
      const relative = change.relative_change === null || change.relative_change === undefined ? "" : `（${(Number(change.relative_change) * 100).toFixed(2)}%）`;
      changeText = `${change.status === "new" ? "新增 " : ""}${Number(change.absolute_change) > 0 ? "+" : ""}${absolute}${relative}`;
    }
    return {
      label: meta.label,
      recent: analyticsMetricText(key, change.recent),
      previous: analyticsMetricText(key, change.previous),
      change: changeText,
      changeClass: Number(change.absolute_change) > 0 ? "up" : (Number(change.absolute_change) < 0 ? "down" : ""),
    };
  });
  PetrolAnalyticsTrendDetails.render({ summaryItems, comparisonNote, comparisonItems });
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
      count: info.available === false ? "暂不可判断" : `${Number(info.recommended_count || 0)} 位`,
    };
  });
  PetrolCustomerWorkbench.renderTabs(tabItems);
  const selected = (summary || {})[analyticsV2.actionType] || {};
  analysisState.actionGoal = selected.goal || "当前分组暂无行动说明";
  analysisState.actionNote = selected.available === false ? selected.message : `候选 ${Number(selected.candidate_count || 0)} 位，当前推荐 ${Number(selected.recommended_count || 0)} 位。`;
  analysisState.actionRule = selected.rule || "当前数据不足，暂不能判断该分组。";
}

export function renderAnalyticsTemporary(payload) {
  if (!PetrolAnalyticsTemporaryObservation) return;
  const observation = payload.temporary_observations || {};
  const dates = Array.isArray(observation.dates) ? observation.dates : [];
  if (!dates.length) {
    PetrolAnalyticsTemporaryObservation.render(null);
    return;
  }
  const items = [
    ["业务日", dates.join("、")],
    ["油品销售结算", analyticsMetricText("fuel_paid_amount", observation.fuel_paid_amount)],
    ["油品订单数", analyticsMetricText("fuel_order_count", observation.fuel_order_count)],
    ["加油量", analyticsMetricText("volume_liters", observation.volume_liters)],
    ["充值本金", analyticsMetricText("recharge_amount", observation.recharge_amount)],
  ].map(([label, value]) => ({ label, value }));
  PetrolAnalyticsTemporaryObservation.render({ message: observation.message || "", items });
}

export function renderAnalyticsOverview(payload) {
  analysisState.analyticsOverviewPayload = payload;
  analyticsV2.cutoff = (payload.data_quality && payload.data_quality.cutoff) || "";
  if (analysisState.analyticsSelectedTrendDate && !(payload.daily_series || []).some((row) => row.business_date === analysisState.analyticsSelectedTrendDate)) {
    analysisState.analyticsSelectedTrendDate = "";
  }
  if (analysisState.analyticsSelectedMonth && !(payload.monthly_series || []).some((row) => row.month === analysisState.analyticsSelectedMonth && row.has_data)) {
    analysisState.analyticsSelectedMonth = "";
  }
  if (document.querySelector('[data-view="analytics"].active')) {
    renderAnalyticsQuality(payload);
    renderAnalyticsSummary(payload);
    renderAnalyticsComparison(payload);
    renderAnalyticsTemporary(payload);
  }
  const intelligence = payload.customer_intelligence || {};
  const model = intelligence.model || {};
  const summary = { ...(intelligence.action_summary || {}), __total: Number(model.personal_customer_count || 0) };
  renderCustomerActionTabs(summary);
  analysisState.sampleNote = `最近 ${Number(model.action_window_business_days || 0)} 个有订单业务日：${model.action_window_from || "—"} 至 ${model.action_window_to || "—"}。${model.sample_message || ""}`;
  analysisState.platformCount = Number(intelligence.platform_account_count || 0);
}

export function renderAnalyticsCustomerListMessage(title, note) {
  return PetrolCustomerWorkbench.renderList({ items: [], emptyTitle: title, emptyNote: note || "" });
}

export function renderAnalyticsCustomersLoading() {
  analysisState.customersStatus = "正在加载客户名单…";
  renderAnalyticsCustomerListMessage("正在加载", "客户名单读取中。");
  const detail = el("customer-detail-content");
  if (!analyticsV2.selectedCustomerId) renderAnalyticsDetailLoading();
}

export function renderAnalyticsCustomersError(error) {
  analysisState.customersStatus = "客户名单加载失败";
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
  const viewLabel = PetrolAnalyticsUI.actionLabel(analyticsV2.actionType) || "推荐名单";
  analysisState.customersStatus = summary.available === false ? `${viewLabel} · 暂不可判断` : `${viewLabel} · 推荐 ${items.length} 位${total > items.length ? `（候选 ${total} 位）` : ""}`;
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
    emptyTitle: summary.available === false ? "当前暂不可判断" : "当前分组暂无推荐",
    emptyNote: summary.message || "可切换其他推荐分组查看。查询指定客户请使用手机号查询。",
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
  analysisState.analyticsSelectedTrendDate = "";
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
  analysisState.analyticsSelectedTrendDate = "";
  analysisState.analyticsSelectedMonth = "";
  analysisState.analyticsActiveMetric = "paid_amount";
  analysisState.analyticsMonthlyMetric = "paid_amount";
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
  analysisState.customersStatus = "站点已切换";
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
  selectMetric(key, monthly = false) {
    if (monthly) { analysisState.analyticsMonthlyMetric = key; if (analysisState.analyticsOverviewPayload) renderAnalyticsMonthlyTrend(analysisState.analyticsOverviewPayload); }
    else { analysisState.analyticsActiveMetric = key; if (analysisState.analyticsOverviewPayload) renderAnalyticsTrend(el("analytics-trend-chart"), analysisState.analyticsOverviewPayload.daily_series, key); }
  },
});
