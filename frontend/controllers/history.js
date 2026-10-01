import { historyState } from "../history-state.js";
export { historyState };
import { money, el, friendlyErrorMessage, fetchJson } from "./shell.js";
import { loadCurrentDashboard, formatNumber, shiftReportDeletionStatus, confirmBatchDeletion } from "./today.js";
import { PetrolHistoryAttention } from "../history-attention.js";
import { PetrolHistoryPage } from "../history-page.js";
import { PetrolHistoryReports } from "../history-reports.js";
import { PetrolHistoryResults } from "../history-results.js";
import { PetrolHistorySources } from "../history-sources.js";
import { PetrolSupplementEditor } from "../supplement-editor.js";
import { notify as showToast } from "../notifications.js";

export function historyStatusLabel(payload) {
  var status = payload.business_day_status || payload.status;
  if (payload.latest_report && payload.latest_report.needs_regeneration) return "班报已补传，需重新生成报表";
  if (payload.shift_report_mode === "skipped" && payload.latest_report && payload.latest_report.generated) return "订单版报表 · 待补班报";
  if (payload.shift_report_mode === "skipped") return "订单版待生成报表";
  if (status === "confirmed" && payload.latest_report && payload.latest_report.generated) return "已完成";
  if (status === "confirmed") return "待生成报表";
  if (payload.has_shift_report || payload.shift_report) return "待确认";
  return "待上传班报";
}

export function renderBusinessDayHistory(rows) {
  if (!PetrolHistoryPage) return;
  PetrolHistoryPage.render(rows.map(function historyRowModel(payload) {
    var summary = payload.summary || {};
    return {
      businessDate: payload.business_date || "--",
      status: historyStatusLabel(payload),
      metrics: payload.order_count
      ? "销售额 ¥" + money.format(Number(summary.paid_amount || 0)) +
        " · 销量 " + money.format(Number(summary.total_volume_liters || 0)) + " L" +
        " · 订单记录 " + String(payload.order_count) + " 条" +
        " · 数据来源 " + String(payload.source_count || 0) + " 个"
      : "订单明细已删除 · 保留班报来源 " + String(payload.source_count || 0) + " 个",
    };
  }));
}

export async function loadBusinessDayHistory() {
  if (PetrolHistoryPage) {
    PetrolHistoryPage.showList();
    PetrolHistoryPage.setLoading();
  }
  try {
    var result = await fetchJson("/api/business-day-history");
    var boundary = result.boundary || "08:00";
    var note = el("history-boundary-note");
    if (note) {
      historyState.boundaryNote = "当前以 " + boundary + " 计算候选日期；每张订单表整体归入订单数最多的业务日。可在系统设置修改。";
    }
    var days = Array.isArray(result.days) ? result.days : [];
    renderBusinessDayHistory(days);
    return days;
  } catch (error) {
    if (PetrolHistoryPage) PetrolHistoryPage.setError(friendlyErrorMessage(error));
    return [];
  }
}

export function renderHistorySection(section, payload) {
  historyState.section = section;

  if (section === "results") {
    var summary = payload.summary || null;
    PetrolHistoryResults.render(summary ? {
      businessDate: payload.business_date,
      items: [
        ["实收金额", formatNumber(summary.paid_amount) + " 元"],
        ["总销量", formatNumber(summary.total_volume_liters) + " 升"],
        ["油品订单", formatNumber(summary.total_fuel_orders) + " 单"],
        ["充值金额", formatNumber(summary.recharge_amount) + " 元"],
      ].map(function historyResultItem(item) { return { label: item[0], value: item[1] }; }),
    } : { empty: { title: "订单明细已删除", note: "该业务日仍保留综合班报。请在“数据来源”中继续删除或重新导入订单明细。" } });
    return;
  }

  if (section === "reports") {
    var vueReport = payload.latest_report || { files: {} };
    var vueFiles = Object.keys(vueReport.files || {}).map(function reportFileModel(type) {
      var file = vueReport.files[type] || {};
      return { type: type, label: { sales_daily: "销售日报", payment_detail: "支付汇总", shift_handover: "班报核对表" }[type] || type, filename: file.filename, url: file.download_url };
    });
    var reportEmpty = !vueFiles.length && {
      title: vueReport.status === "generating" ? "报表正在生成" : (vueReport.status === "failed" ? "报表生成失败" : (vueReport.needs_regeneration ? "数据来源已变化，旧报表已失效" : "该业务日还没有报表")),
      note: vueReport.status === "generating" ? "生成完成并通过来源一致性校验后，文件才会开放下载。" : (vueReport.status === "failed" ? (vueReport.failure_reason || "本次未发布任何报表文件，请核对后重新生成。") : (vueReport.needs_regeneration ? "请重新核对并生成报表，新的三张表会包含当前班报数据。" : "确认结果后，可回到今日工作生成正式报表。")),
    };
    PetrolHistoryReports.render({ files: vueFiles, empty: reportEmpty });
    return;
  }

  if (section === "sources") {
    var sourceItems = (payload.source_batches || []).map(function sourceModel(source) {
      var shift = source.kind === "shift_report";
      return { id: source.id, shift: shift, name: source.filename || "来源文件", meta: "导入时间 " + (source.created_at || "--") + (shift ? " · 综合班报 · " + (source.gun_count || 0) + " 枪" : "") };
    });
    PetrolHistorySources.render({ items: sourceItems, empty: !sourceItems.length });
    return;
  }

  if (section === "attention") {
    var issueItems = (payload.reconciliation || []).filter(function isIssue(row) { return row.status !== "matched"; }).map(function issueModel(issue) {
      return { title: issue.label || "待核对事项", detail: issue.message || (issue.difference != null ? "差异 " + formatNumber(issue.difference) : "需要人工核对") };
    });
    PetrolHistoryAttention.render({ items: issueItems, empty: !issueItems.length });
    return;
  }

  // 进入历史业务日的修正区 = 明确的用户导航意图：通知补录编辑器切换并加载该日期。
  if (PetrolSupplementEditor && typeof PetrolSupplementEditor.selectDate === "function") {
    PetrolSupplementEditor.selectDate(payload.business_date);
  }
}

export async function openHistoricalBusinessDay(date, section) {
  if (PetrolSupplementEditor?.guardNavigation
      && !(await PetrolSupplementEditor.guardNavigation())) return false;
  var requestToken = ++historyState.historyDetailRequestToken;
  var detail = el("history-day-detail");
  var target = el("history-detail-content");
  historyState.historicalBusinessDayPayload = null;
  if (PetrolHistoryPage) PetrolHistoryPage.hideForDetail();
  historyState.detailOpen = true;
  historyState.section = "";
  try {
    var payload = await fetchJson(
      "/api/business-days/" + encodeURIComponent(date) + "/history-detail",
    );
    if (requestToken !== historyState.historyDetailRequestToken) return;
    historyState.historicalBusinessDayPayload = payload;
    renderHistorySection(section || "results", payload);
  } catch (error) {
    if (requestToken !== historyState.historyDetailRequestToken) return;
    historyState.historicalBusinessDayPayload = null;
    if (PetrolHistoryPage) PetrolHistoryPage.showList();
    historyState.detailOpen = false;
    throw error;
  }
}

export async function deleteHistoricalSourceBatch(batchId) {
  var source = (historyState.historicalBusinessDayPayload && historyState.historicalBusinessDayPayload.source_batches || []).find(function findSource(item) {
    return item.id === batchId;
  });
  if (!source) return;
  var businessDate = historyState.historicalBusinessDayPayload.business_date;
  var batch = Object.assign({}, source, {
    business_dates: source.business_dates || [businessDate],
    day_flags: {},
  });
  if (!confirmBatchDeletion(batch)) return;
  const reason = window.prompt("请填写本次删除来源的原因：", "");
  if (!reason?.trim()) return;
  const revisions = source.expected_revisions || {};
  var payload = await fetchJson("/api/imports/" + encodeURIComponent(batchId), {
    method: "DELETE", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason: reason.trim(), expected_revisions: revisions,
      expected_revision: source.kind === "shift_report" ? revisions[businessDate] : undefined }),
  });
  var message = payload.kind === "shift_report"
    ? "已删除班报导入记录“" + payload.filename + "”。" + shiftReportDeletionStatus(payload)
    : "已删除来源记录“" + payload.filename + "”。";
  showToast("success", message);
  var days = await loadBusinessDayHistory();
  await loadCurrentDashboard();

  var dayStillExists = days.some(function sameBusinessDay(day) {
    return day.business_date === businessDate;
  });
  if (dayStillExists) {
    await openHistoricalBusinessDay(businessDate, "sources");
  } else {
    historyState.historicalBusinessDayPayload = null;
    if (PetrolHistoryPage) PetrolHistoryPage.showList();
    historyState.detailOpen = false;
  }
}
