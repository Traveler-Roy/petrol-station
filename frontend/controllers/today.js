import { buildTodayWorkflowTask } from '../today-workflow-model.js';
import { dateReadOnly, effectivePermissions } from '../history-protection.js';
import { todayState } from "../today-state.js";
export { todayState };
import { shellState, beginDayRequestEpoch, money, el, updateGlobalNav, globalNavState, num, todayHandoverScopeKey, currentTodayHandoverScopeKey, beginTodayWorkflowAction, requestTodayPriceDetailResolution, selectPreviewBusinessDate, setMessage, logOperation, fetchJson } from "./shell.js";
import { settingsState, escapeAttribute } from "./settings.js";
import { PetrolAppBridge } from "../app-context.js";
import { PetrolReconciliationList } from "../reconciliation-list.js";
import { PetrolShiftReportPanel } from "../shift-report-panel.js";
import { PetrolSupplementEditor } from "../supplement-editor.js";
import { PetrolTodayWorkflowProgress } from "../today-workflow-progress.js";
import { PetrolTodayWorkflowTask } from "../today-workflow-task.js";
import { PetrolStationAPI } from "../api.js";
import { PetrolWorkflow } from "../workflow-state.js";
import { notify as showToast } from "../notifications.js";
import { guardDailyPrices } from '../daily-prices-editor.js';
import { guardDailyReturns } from '../daily-returns-editor.js';

export async function loadDashboardDays() {
  const epoch = shellState.stationSwitchEpoch;
  const dayEpoch = beginDayRequestEpoch();
  let payload;
  try {
    payload = await fetchJson("/api/business-days");
    // 切站或更新的业务日请求已发出：旧响应作废，不覆盖当前界面（返回 null 由调用方静默放弃）。
    if (epoch !== shellState.stationSwitchEpoch || dayEpoch !== shellState.dayRequestEpoch) return null;
  } catch (error) {
    // 过期请求的失败同样静默退出，不得清空/污染当前界面或误报刷新失败。
    if (epoch !== shellState.stationSwitchEpoch || dayEpoch !== shellState.dayRequestEpoch) return null;
    throw error;
  }
  const days = payload.days || [];
  // 重建选项后让下拉显示与当前数据保持一致，否则浏览器默认选中第一项，
  // 会出现“下拉显示 A 日、页面数据还是 B 日”的脱节。
  const stillExists = days.some((item) => item.business_date === shellState.activeBusinessDate);
  const nextActive = stillExists ? shellState.activeBusinessDate : (days[0]?.business_date ?? "");
  updateGlobalNav({ businessDays: days.map((item) => item.business_date), activeBusinessDate: nextActive });
  return days;
}

export async function prepareStationDashboard(stationName) {
  const options = { stationName };
  const directory = await fetchJson("/api/business-days", options);
  const days = directory.days || [];
  const date = days[0]?.business_date || "";
  const payload = date ? await fetchJson(`/api/business-days/${encodeURIComponent(date)}?include_analytics=false`, options) : null;
  return { days, payload };
}

export async function loadCurrentDashboard(prepared) {
  if (prepared) {
    updateGlobalNav({ businessDays: prepared.days.map((item) => item.business_date), activeBusinessDate: prepared.payload?.business_date || "" });
    renderDashboardPayload(prepared.payload);
    if (prepared.payload) return loadShiftForBusinessDay(prepared.payload.business_date);
    return true;
  }
  const epoch = shellState.stationSwitchEpoch;
  try {
    const days = await loadDashboardDays();
    if (days === null) return null; // 切站在途：旧响应已作废，由新一次的加载接管界面
    const navState = globalNavState();
    const current = navState ? navState.activeBusinessDate : el("business-day-select")?.value;
    if (days.length) return await loadDashboardDay(current || days[0].business_date);
    if (shellState.activeBusinessDate && PetrolSupplementEditor?.guardNavigation
        && !(await PetrolSupplementEditor.guardNavigation())) return false;
    renderDashboardPayload(null);
    return true;
  } catch {
    // loadDashboardDays/loadDashboardDay 内部已把过期失败降级为静默；
    // 能走到这里的只有“仍属当前站点”的新鲜失败，才允许清空并报告。
    if (epoch !== shellState.stationSwitchEpoch) return null;
    if (PetrolSupplementEditor?.guardNavigation
        && !(await PetrolSupplementEditor.guardNavigation())) return false;
    renderDashboardPayload(null);
    return false;
  }
}

export async function loadDashboardDay(value, dayEpochArg, options = {}) {
  if (!value) return false;
  if (shellState.activeBusinessDate && value !== shellState.activeBusinessDate && PetrolSupplementEditor && PetrolSupplementEditor.guardNavigation
      && !(await PetrolSupplementEditor.guardNavigation())) {
    updateGlobalNav({ activeBusinessDate: shellState.activeBusinessDate });
    return false;
  }
  const epoch = shellState.stationSwitchEpoch;
  // 新一次业务日加载：作废上一次业务在途的主请求与子请求（同站点快速切日场景）。
  // 调用方已自建代次时沿用之，避免同一意图被自身重复作废旧请求。
  const dayEpoch = dayEpochArg === undefined ? beginDayRequestEpoch() : dayEpochArg;
  const stale = () => epoch !== shellState.stationSwitchEpoch || dayEpoch !== shellState.dayRequestEpoch;
  let payload;
  try {
    payload = await fetchJson(`/api/business-days/${encodeURIComponent(value)}?include_analytics=false`);
    // 切站或业务日已切换：旧响应作废，保持当前界面不被覆盖。
    if (stale()) return false;
  } catch (error) {
    // 过期请求的失败静默退出：不得恢复下拉、不得重载旧日，以免作废更新的选择。
    if (stale()) return false;
    throw error;
  }
  renderDashboardPayload(payload, options);
  // 主业务日请求完成后仍须等待同一代次的班报子请求：报表预览的业务日
  // 语义事件在本函数返回后才发布，不能让旧日班报的晚到响应跨越新业务日。
  if (stale()) return false;
  const shiftLoaded = await loadShiftForBusinessDay(value, epoch, dayEpoch);
  if (stale()) return false;
  if (shiftLoaded === false) {
    // 主数据已渲染（新业务日生效）；班报刷新失败按部分刷新提示。
    showToast("warning", `业务日 ${value} 已切换，但交接班数据刷新失败，请重新选择该业务日。`);
  }
  return true;
}

export function renderDashboardPayload(payload, options = {}) {
  if (!payload || payload.business_date !== todayState.latestBusinessDayPayload?.business_date) {
    todayState.confirmedByDraft = "";
    todayState.confirmedReasonDraft = "";
  }
  // 整理模块保存保留当前组件和撤销记录；换日及其他刷新仍重新派生进度。
  if (!options.preserveWorkflowStep || payload?.business_date !== todayState.latestBusinessDayPayload?.business_date) todayState.viewedWorkflowStep = null;
  if (!payload || !payload.business_date) {
    renderShiftReportPanel();
    renderTodayWorkspace(null);
    setMessage("muted", "暂无历史订单，请上传订单明细。");
    // 渲染成功后才提交状态：渲染抛错时旧业务日保持有效，调用方可完整回退。
    todayState.uploadId = null;
    shellState.activeBusinessDate = null;
    todayState.latestSummary = null;
    todayState.latestBusinessDayPayload = null;
    if (PetrolSupplementEditor && typeof PetrolSupplementEditor.setMainBusinessDate === "function") {
      PetrolSupplementEditor.setMainBusinessDate(null, true);
    }
    updateGlobalNav({ activeBusinessDate: "" });
    return;
  }
  const nextUploadId = payload.upload_id || null;
  todayState.latestBusinessDayPayload = payload;
  todayState.latestSummary = payload.summary;
  renderShiftReportPanel();
  renderTodayWorkspace(payload);
  // 渲染成功后才提交业务日：上述任一步抛错时 activeBusinessDate 仍是旧值，
  // selectPreviewBusinessDate 的 catch 才能正确恢复下拉与状态。
  todayState.uploadId = nextUploadId;
  // 仅主业务日真正变化时通知补录编辑器重置；同日刷新保留用户正在查看的补录日期。
  const dayChanged = payload.business_date !== shellState.activeBusinessDate;
  shellState.activeBusinessDate = payload.business_date;
  if (PetrolSupplementEditor && typeof PetrolSupplementEditor.setMainBusinessDate === "function") {
    PetrolSupplementEditor.setMainBusinessDate(payload.business_date, dayChanged);
  }
  updateGlobalNav({ activeBusinessDate: payload.business_date });
}

export function formatNumber(value) {
  return money.format(Number(value || 0));
}

export function renderWorkflowOrderContext(payload) {
  const source = (payload?.source_batches || []).find(item => item.kind !== "shift_report");
  todayState.orderFilename = source?.filename || "订单明细已导入";
}

export { buildTodayWorkflowTask, todayWorkflowAction, workflowSourceFilename } from '../today-workflow-model.js';

export function renderCurrentWorkflowTask(step, payload) {
  const state = PetrolWorkflow.derive(payload);
  const taskModel = buildTodayWorkflowTask(state.complete && todayState.viewedWorkflowStep == null ? null : step, payload, state);
  PetrolTodayWorkflowTask.render(taskModel);
  if (step === 2) renderWorkflowOrderContext(payload);
}

export async function navigateWorkflowStep(value, triggerButton) {
  const target = Number(value);
  if (!Number.isInteger(target) || target < 1 || target > 3 || todayState.handoverClosing) return false;
  if (target > 1 && !todayState.latestBusinessDayPayload?.summary) return false;
  const state = PetrolWorkflow.derive(todayState.latestBusinessDayPayload);
  if (target > state.currentStep && !state.complete) return false;
  if (target === todayState.viewedWorkflowStep && !todayState.shiftDetailOpen) return true;
  const release = beginTodayWorkflowAction(triggerButton);
  if (!release) return false;
  const scope = currentTodayHandoverScopeKey();
  todayState.workflowNavigating = true;
  try {
    if (!guardDailyPrices() || !guardDailyReturns()) return false;
    if (todayState.shiftDetailOpen && !(await PetrolAppBridge.closeTodayHandover())) return false;
    if (scope !== currentTodayHandoverScopeKey()) return false;
    todayState.viewedWorkflowStep = target;
    todayState.shiftDetailOpen = false;
    renderTodayWorkspace(todayState.latestBusinessDayPayload);
    requestAnimationFrame(() => el('workflow-current-task')?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
    return true;
  } finally {
    todayState.workflowNavigating = false;
    release();
  }
}

export function returnToPreviousWorkflowStep() {
  const step = todayState.viewedWorkflowStep ?? PetrolWorkflow.derive(todayState.latestBusinessDayPayload).currentStep;
  if (step > 1) return navigateWorkflowStep(step - 1);
  return false;
}

export function renderWorkflowProgress(state, viewedStep) {
  PetrolTodayWorkflowProgress.render(PetrolWorkflow.progressItems(state, viewedStep));
}

export function updateTodayNavigationStatus(state) {
  var text = state.complete ? "数据准备完成" : "进行到第 " + state.currentStep + " 步";
  updateGlobalNav({ todayStatus: text });
  todayState.completionStatus = text;
}

export function renderTodayDashboardEntry(payload, visible) {
  var panel = el("today-dashboard-entry");
  if (!panel) return;
  todayState.dashboardEntryVisible = Boolean(visible && payload?.summary);
}

export async function triggerDownload(url, filename) {
  // 普通 <a href> 无法携带 X-Station；统一模块先带站点头取回 Blob，
  // 再下载本地 object URL，确保历史与当日报表不串站。
  return PetrolStationAPI.download(url, { filename: filename });
}

export function todaySupplementMissingCount(payload) {
  return (payload?.supplement_requirements || []).filter((item) => item.status === "missing").length;
}

export function renderTodayWorkspace(payload) {
  todayState.latestBusinessDayPayload = payload || null;
  const state = PetrolWorkflow.derive(payload);
  if (![1, 2, 3].includes(todayState.viewedWorkflowStep)) todayState.viewedWorkflowStep = null;
  const workflowStep = todayState.viewedWorkflowStep ?? state.currentStep;
  todayState.dateLabel = payload?.business_date ? '业务日 ' + payload.business_date : '当前业务日';
  renderWorkflowProgress(state, todayState.viewedWorkflowStep);
  updateTodayNavigationStatus(state);
  todayState.workflowVisible = true;
  todayState.preparationComplete = state.complete;
  todayState.showPreparationReady = state.complete && todayState.viewedWorkflowStep == null;
  todayState.workflowStep = workflowStep;
  renderTodayDashboardEntry(payload, true);
  renderCurrentWorkflowTask(workflowStep, payload);
}

export async function advanceWorkflowView(triggerButton) {
  const state = PetrolWorkflow.derive(todayState.latestBusinessDayPayload);
  const step = todayState.viewedWorkflowStep ?? state.currentStep;
  if (step < 3) return navigateWorkflowStep(step + 1, triggerButton);
  if (!state.complete || todayState.handoverClosing || !guardDailyReturns()) return false;
  todayState.viewedWorkflowStep = null;
  renderTodayWorkspace(todayState.latestBusinessDayPayload);
  return true;
}

export async function skipShiftReport() {
  if (!shellState.activeBusinessDate) {
    setMessage("warning", "请先选择要核对资料的业务日。");
    return;
  }
  var confirmed = window.confirm(
    "确认暂不上传班报？\n\n订单资料可用于核对参考；正式出报仍须核对完整的走字、回罐、单价和实际收款。以后补传班报需重新核对。",
  );
  if (!confirmed) return;
  await fetchJson("/api/business-days/" + encodeURIComponent(shellState.activeBusinessDate) + "/skip-shift-report", { method: "POST" });
  todayState.viewedWorkflowStep = null;
  await loadDashboardDay(shellState.activeBusinessDate);
  setMessage("success", shellState.activeBusinessDate + " 已登记暂不上传班报，正式出报仍须在报表中补齐并核对必要资料。");
  showToast("success", "可查看资料参考；请继续补齐确认财务事实。");
}

export async function loadShiftForBusinessDay(businessDate, epochArg, dayEpochArg) {
  if (!businessDate) return true;
  // 子请求继承发起它的主业务日请求代次；不能在 await 之后读取新的全局代次，
  // 否则旧业务日的班报响应会错误地归属到新业务日。
  const epoch = epochArg === undefined ? shellState.stationSwitchEpoch : epochArg;
  const dayEpoch = dayEpochArg === undefined ? shellState.dayRequestEpoch : dayEpochArg;
  const stale = () => epoch !== shellState.stationSwitchEpoch || dayEpoch !== shellState.dayRequestEpoch;
  try {
    await fetchJson(`/api/shifts/${encodeURIComponent(businessDate)}`);
    if (stale()) return null;
    return true;
  } catch (error) {
    if (stale()) return null;
    // 尚无班报是新业务日的正常状态；其他失败由主流程显示部分刷新提示。
    return Boolean(error && error.status === 404);
  }
}

export function renderReconciliation(checks, targetId = "reconciliation-list") {
  const items = Array.isArray(checks) ? checks.map((check, index) => {
    if (check.status === "matched") return { key: `${index}-${check.label}`, label: check.label, status: "matched", message: "已对平" };
    if (check.status === "difference") return { key: `${index}-${check.label}`, label: check.label, status: "difference", message: `差异 ${money.format(check.difference)}` };
    return { key: `${index}-${check.label}`, label: check.label, status: "pending", message: check.message || "待补录或待确认" };
  }) : [];
  PetrolReconciliationList.render(targetId, items);
}

export function sourceDeletionCleanupStatus(payload) {
  const cleared = payload.cleared_business_dates || [];
  return cleared.length
    ? `业务日 ${cleared.join('、')} 的来源已全部删除，补录、价格、回罐和报表修改已清空；重新上传将从原始资料开始。`
    : '当天还有其他来源，已保留共同使用的补录和报表修改。';
}

export function shiftReportDeletionStatus(payload) {
  const invalidated = Number(payload.reports_invalidated || 0);
  const reportStatus = invalidated > 0
    ? `已生成的 ${invalidated} 个报表批次已失效并保留审计文件；`
    : "该业务日没有已生成报表；";
  return `业务日已回到待上传班报状态；${reportStatus}${sourceDeletionCleanupStatus(payload)}重新上传后请核对，正式出报仍须在报表中补齐并核对必要资料。`;
}

export function deletionSuccessMessage(payload) {
  if (payload.kind === "shift_report") {
    return `已删除班报导入记录「${payload.filename}」。${shiftReportDeletionStatus(payload)}`;
  }
  const removed = payload.deleted_orders != null ? `，移除 ${payload.deleted_orders} 条订单` : "";
  const purged = Number(payload.reports_invalidated || 0);
  const reportNote = purged > 0 ? `；已生成的 ${purged} 个报表批次已失效，原文件保留审计，修正数据后可重新生成` : "";
  return `已删除订单导入记录「${payload.filename}」${removed}${reportNote}。${sourceDeletionCleanupStatus(payload)}`;
}

export function confirmBatchDeletion(batch) {
  const counts = batch.order_counts || {};
  const flags = batch.day_flags || {};
  const days = batch.business_dates || [];
  if (batch.kind === "shift_report") {
    return window.confirm([
      `确定删除班报导入记录「${batch.filename}」？`,
      `业务日：${days.join("、") || "无"}`,
      "删除后该业务日回到待上传班报状态；相关报表失效，原文件保留审计。",
      "当天全部来源删完后，补录、价格、回罐、走字、油罐和报表修改将同时清空，重新上传从头开始。",
      "原始 Excel 文件保留。",
    ].join("\n"));
  }
  const flaggedDays = days.filter((day) => flags[day]?.has_shift || flags[day]?.has_reports);
  const lines = [
    `确定删除订单导入记录「${batch.filename}」？`,
    `覆盖业务日：${days.join("、") || "无"}`,
    `订单总数：${counts.total || 0}（油品 ${counts.fuel || 0} / 充值 ${counts.recharge || 0} / 便利店 ${counts.store || 0}）`,
  ];
  if (flaggedDays.length) {
    lines.push(`业务日 ${flaggedDays.join("、")} 已有交接班/报表数据；删除订单后相关报表失效，原文件保留审计。`);
  }
  lines.push("当天全部来源删完后，补录、价格、回罐、走字、油罐和报表修改将同时清空，重新上传从头开始。");
  lines.push("原始 Excel 文件保留。");
  return window.confirm(lines.join("\n"));
}

export function round2(value) {
  return Math.round((Number(value) + Number.EPSILON) * 100) / 100;
}

export function setShiftFeedback(message, type = "info") { todayState.shiftFeedback = message || ""; todayState.shiftFeedbackType = type; }

export function returnOilSupplementData() {
  return todayState.latestBusinessDayPayload?.supplements?.return_oil?.data || {};
}

export function returnOilValue(oil) {
  const rows = Array.isArray(returnOilSupplementData().rows) ? returnOilSupplementData().rows : [];
  const row = rows.find((item) => item.oil === oil);
  return row && row.liters != null ? row.liters : "";
}

export function renderShiftGunTable(report) {
  const format = value => money.format(num(value));
  return { rows: (report.guns || []).map(gun => ({ missed: num(gun.missed_volume) > 0, values: [gun.gun_no, gun.oil, format(gun.price), format(gun.start_volume), format(gun.end_volume), format(gun.volume), format(gun.missed_volume)] })), volume: format(report.gun_total?.volume), missed: format(round2((report.guns || []).reduce((sum, gun) => sum + num(gun.missed_volume), 0))) };
}

export function renderShiftOilTable(report) {
  const format = value => money.format(num(value));
  const total = report.oil_total || {};
  return { rows: (report.oils || []).map(row => [row.oil, format(row.machine_price ?? row.price), format(row.volume), format(row.receivable_amount ?? row.receivable), format(row.paid_amount ?? row.received)]), total: total.volume != null ? ["合计", "", format(total.volume), format(total.receivable_amount ?? total.receivable), format(total.paid_amount ?? total.received)] : null };
}

export function renderShiftReportPanel() {
  const payload = todayState.latestBusinessDayPayload;
  const report = payload?.shift_report;
  if (!payload || !report) {
    PetrolShiftReportPanel.render({ empty: true });
    return;
  }
  const supplement = todayState.latestBusinessDayPayload?.supplements?.return_oil || null;
  const data = supplement?.data || {};
  const returnRows = Array.isArray(data.rows) ? data.rows : [];
  const hasReturned = returnRows.some((row) => num(row.liters) > 0);
  const returnedTotal = round2(returnRows.reduce((sum, row) => sum + num(row.liters), 0));
  const gross = num(report.meter_gross_volume ?? report.gun_total?.volume);
  const orderVolume = num(payload.summary?.total_volume_liters);
  const net = round2(gross - returnedTotal);
  const confirmed = payload.business_day_status === "confirmed";
  const confirmedBy = todayState.shiftConfirmedBy[payload.business_date] || "";
  const caliberNote = hasReturned ? "净销量=毛走字−人工回罐修订" : "系统班报口径，无额外回罐修订";
  const shiftPanelModel = {
    empty: false,
    shiftLabel: report.shift_label || report.shift_date || "--",
    shiftTime: `${report.shift_start || "--"} ~ ${report.shift_end || "--"}`,
    filename: report.filename || "--",
    stationName: report.report_station_name || "--",
    confirmed,
    confirmedBy,
    warnings: report.warnings || [],
    gunTable: renderShiftGunTable(report),
    caliberNote,
    cards: [
      { label: "油机毛走字合计", value: `${money.format(gross)} 升` },
      { label: "回罐修订", value: hasReturned ? `${money.format(returnedTotal)} 升` : "系统口径 0.00 升" },
      { label: "净销量", value: `${money.format(net)} 升` },
      { label: "订单口径油量", value: `${money.format(orderVolume)} 升` },
      { label: "差异（毛−订单）", value: `${money.format(round2(gross - orderVolume))} 升` },
      { label: "差异（净−订单）", value: `${money.format(round2(net - orderVolume))} 升` },
    ],
    oilTable: renderShiftOilTable(report),
  };
  PetrolShiftReportPanel.render(shiftPanelModel);
  renderReconciliation(payload.reconciliation || [], "shift-reconciliation-list");
}

export async function confirmShiftReport(triggerButton) {
  if (!shellState.activeBusinessDate || todayState.handoverClosing) return;
  const releaseAction = beginTodayWorkflowAction(triggerButton);
  if (!releaseAction) return;
  const businessDate = shellState.activeBusinessDate;
  const stationName = settingsState.stationSettings?.active_station || "";
  const actionScope = todayHandoverScopeKey(businessDate, stationName);
  const actionStationEpoch = shellState.stationSwitchEpoch;
  const actionDayEpoch = shellState.dayRequestEpoch;
  const isCurrentScope = () => shellState.activeBusinessDate === businessDate
    && (settingsState.stationSettings?.active_station || "") === stationName
    && shellState.stationSwitchEpoch === actionStationEpoch
    && shellState.dayRequestEpoch === actionDayEpoch
    && currentTodayHandoverScopeKey() === actionScope;
  try {
    var resolution = await requestTodayPriceDetailResolution(businessDate);
    if (resolution === "return") {
      await PetrolAppBridge.openTodayPriceDetail();
      return;
    }
    if (resolution === "stale" || !isCurrentScope()) return;
    const confirmedBy = todayState.confirmedByDraft?.trim() || "";
    const reason = todayState.confirmedReasonDraft?.trim() || '';
    const result = await fetchJson(`/api/business-days/${encodeURIComponent(businessDate)}/confirm-shift-report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirmed_by: confirmedBy, reason,
        expected_revision:todayState.latestBusinessDayPayload?.shift_report?.confirmation_revision }),
      stationName,
    });
    // 请求已写入原站点/业务日；晚到响应不得改写新作用域的确认态或刷新日期。
    if (!isCurrentScope()) return;
    todayState.shiftConfirmedBy[businessDate] = result?.confirmed_by || confirmedBy;
    todayState.confirmedReasonDraft = '';
    setMessage("success", `${businessDate} 班报已确认。`);
    showToast("success", `${businessDate} 班报已确认。`);
    logOperation("确认班报", confirmedBy ? `${businessDate}（确认人：${confirmedBy}）` : businessDate);
    todayState.viewedWorkflowStep = null;
    await loadDashboardDay(businessDate);
  } catch (error) {
    // 作用域切换后的旧请求失败不属于当前页面，不向新上下文弹出错误。
    if (isCurrentScope()) throw error;
  } finally {
    releaseAction();
  }
}
