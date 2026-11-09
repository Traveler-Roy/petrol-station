import { dateReadOnly, effectivePermissions } from '../history-protection.js';
import { todayState } from "../today-state.js";
export { todayState };
import { shellState, beginDayRequestEpoch, money, el, updateGlobalNav, globalNavState, num, todayHandoverScopeKey, currentTodayHandoverScopeKey, beginTodayWorkflowAction, requestTodayPriceDetailResolution, selectPreviewBusinessDate, setMessage, logOperation, fetchJson } from "./shell.js";
import { settingsState, escapeAttribute } from "./settings.js";
import { PetrolAppBridge } from "../app-context.js";
import { PetrolCompletedReportList } from "../completed-report-list.js";
import { PetrolCompletedSummary } from "../completed-summary.js";
import { PetrolReconciliationList } from "../reconciliation-list.js";
import { PetrolShiftReportPanel } from "../shift-report-panel.js";
import { PetrolSupplementEditor } from "../supplement-editor.js";
import { PetrolTodayWorkflowProgress } from "../today-workflow-progress.js";
import { PetrolTodayWorkflowTask } from "../today-workflow-task.js";
import { PetrolStationAPI } from "../api.js";
import { PetrolWorkflow } from "../workflow-state.js";
import { notify as showToast } from "../notifications.js";
import { guardDailyPrices } from '../daily-prices-editor.js';
import { guardSalesWorkbench } from '../sales-workbench.js';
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

export function todayWorkflowAction(id, label, className) {
  return { id: id, label: label, className: className || "primary-button" };
}

export function workflowSourceFilename(payload, kind) {
  var source = (payload?.source_batches || []).find(function matchWorkflowSource(item) {
    return kind === "shift_report" ? item.kind === "shift_report" : item.kind !== "shift_report";
  });
  return source?.filename || (kind === "shift_report" ? "未找到班报来源文件记录" : "未找到订单来源文件记录");
}

export function buildTodayWorkflowTask(step, payload, state) {
  if (step === 3 && !dateReadOnly(payload?.mutation_permissions)) return {
    title: '整理销售明细',
    description: '按原始订单筛选、合并和填写采用价位；保存整理后，分别写入销售快报与交接班价档。',
    dailyPrices: true, businessDate: payload?.business_date,
    actions: (payload?.supplements?.sales_workbench || payload?.supplements?.daily_prices) ? [todayWorkflowAction('workflow-continue-next-step', '继续回罐核对')] : [],
  };
  if (step === 4 && !dateReadOnly(payload?.mutation_permissions)) return {
    title: '回罐核对与补录',
    description: '按油品填写回罐，统一归入原价档；无回罐请明确确认，差额保留供核对。',
    dailyReturns: true, businessDate: payload?.business_date,
    actions: payload?.daily_return_review?.confirmed ? [todayWorkflowAction('workflow-continue-next-step', '继续表内核对')] : [],
  };
  if (dateReadOnly(payload?.mutation_permissions)) return {
    title: '查看已保存的历史资料',
    description: '该日期只读。人工快报等缺项继续标记缺失；可查询、下载或按既有事实重新生成。',
    actions: [todayWorkflowAction('workflow-show-full-shift','查看油交接班资料','secondary-button'),
      todayWorkflowAction('workflow-open-report-preview','查看报表预览与下载')],
  };
  var hasShiftReport = Boolean(payload?.shift_report);
  var orderOnly = payload?.shift_report_mode === "skipped";
  var completed = Boolean(state?.complete || (state && step < state.currentStep));

  if (step === 1 && payload?.summary) return {
    title: "订单明细已上传",
    description: "服务端已载入此业务日的订单数据。可以继续后续步骤，也可以选择重新上传。",
    status: "第 1 步已完成",
    recap: [["上传状态", "已完成"], ["来源文件", workflowSourceFilename(payload, "order")], ["业务日", payload.business_date || "—"]]
      .map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
    actions: [todayWorkflowAction("workflow-continue-next-step", "继续下一步"), todayWorkflowAction("workflow-order-upload", "重新上传订单", "secondary-button")],
  };

  if (orderOnly && (step === 2 || step === 6)) return {
    title: step === 2 ? "班报步骤已跳过" : (step === 5 ? "快报明细步骤已跳过" : "班报确认步骤已跳过"),
    description: "本业务日暂不上传原班报。订单资料可独立核对，正式出报仍须核对完整的走字、回罐、单价和实际收款。",
    status: "待核对确认财务",
    recap: [["班报状态", "未上传 · 已选择跳过"], ["来源订单", workflowSourceFilename(payload, "order")]]
      .map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
    actions: [todayWorkflowAction("workflow-continue-next-step", "继续下一步"), todayWorkflowAction("workflow-upload-shift-report", "补传班报", "secondary-button")],
  };

  if (step === 2 && hasShiftReport && completed) return {
    title: "综合班报已上传",
    description: "服务端已载入当天综合班报。可以继续核对，也可以重新选择班报文件。",
    status: "第 2 步已完成",
    recap: [["上传状态", "已完成"], ["来源文件", workflowSourceFilename(payload, "shift_report")], ["业务日", payload.business_date || "—"]]
      .map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
    actions: [todayWorkflowAction("workflow-continue-next-step", "继续下一步"), todayWorkflowAction("workflow-shift-upload", "重新选择班报", "secondary-button")],
  };

  if (step === 5 && completed) {
    var quickDetailMissing = (payload?.supplement_requirements || []).some(function missingPriceDetail(item) {
      return item.key === "price_detail" && item.status === "missing";
    });
    return {
      title: "快报明细步骤已处理",
      description: quickDetailMissing ? "快报明细仍待补录；这不会阻止普通页面导航，可稍后返回填写。" : "服务端记录的流程已越过快报明细步骤。",
      status: quickDetailMissing ? "快报明细待补录" : "第 5 步已完成",
      recap: [["快报明细", quickDetailMissing ? "尚未填写" : "已保存"]]
        .map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
      actions: [todayWorkflowAction("workflow-continue-next-step", "继续下一步"), ...(quickDetailMissing ? [todayWorkflowAction("workflow-open-today-price-detail", "返回表内补录与核对", "secondary-button")] : [])],
    };
  }

  if (step === 7 && state?.complete) {
    var files = payload?.latest_report?.files || {};
    var reportRows = Object.keys(files).map(function reportRecap(type) {
      return { label: type, value: files[type]?.filename || "已生成" };
    });
    return {
      title: "今日报表已生成",
      description: "生成状态和文件清单均来自服务端，可打开预览查看或重新生成。",
      status: "第 7 步已完成",
      recap: reportRows,
      actions: [todayWorkflowAction("workflow-open-report-preview", "查看报表"), todayWorkflowAction("workflow-return-to-completed", "返回今日完成", "secondary-button")],
    };
  }

  if (step === 1) return {
    title: "上传今天的订单明细",
    description: "系统按表内支付时间识别业务日，不会按文件名或下载时间判断。",
    actions: [todayWorkflowAction("workflow-order-upload", "选择订单明细")],
  };
  if (step === 2) return {
    title: hasShiftReport ? "综合班报已上传" : "上传班报（可选）",
    description: hasShiftReport
      ? "已载入当天综合班报。可以查看油交接班数据，或返回上一步重新处理订单。"
      : "有班报时可继续核对；当天没有班报，可先登记暂不上传并查看订单资料参考。",
    actions: hasShiftReport
      ? [todayWorkflowAction("workflow-show-full-shift", "查看油交接班数据", "secondary-button")]
      : [todayWorkflowAction("workflow-shift-upload", "选择综合班报"), todayWorkflowAction("workflow-skip-shift-report", "暂不上传，先在表内核对", "secondary-button")],
  };
  if (step === 5) {
    var shiftCheck = (payload?.reconciliation || []).find(function findShift(row) { return row.key === "shift_net_volume"; });
    var issue = shiftCheck && shiftCheck.status === "difference";
    var reviewText = shiftCheck && shiftCheck.system_value != null
      ? "订单口径 " + formatNumber(shiftCheck.system_value) + " 升；班报口径 " + formatNumber(shiftCheck.reference_value) + " 升；差异 " + formatNumber(shiftCheck.difference) + " 升。"
      : "系统已完成订单与班报核对。";
    return {
      title: "在报表中补录与核对",
      description: "进入三张报表，点击黄色格填写走字、回罐、单价和实际收款；保存资料并核对班报后生成，无需重复录入。",
      actions: [todayWorkflowAction("workflow-open-today-price-detail", "在报表中补录与核对")],
      review: {
        kind: issue ? "warning" : "success",
        title: issue ? "发现 1 项需要确认" : "核对通过",
        text: reviewText,
        button: todayWorkflowAction("workflow-show-full-shift", "核对完整油交接班表", "secondary-button"),
      },
      afterActions: [todayWorkflowAction(issue ? "workflow-acknowledge-difference" : "workflow-review-complete", issue ? "我已核对差异，继续确认" : "继续确认结果", "secondary-button")],
    };
  }
  if (step === 6) {
    var summary = payload?.summary || {};
    var report = payload?.shift_report || {};
    var comparison = report.comparison || {};
    return {
      title: "确认班报与订单核对结果",
      confirmationFields: true,
      description: "确认前仍可重新打开油交接班表修改；确认后即可进入最终报表预览。",
      recap: [["订单业务日", payload?.business_date || "—"], ["班报业务日", report.business_date || payload?.business_date || "—"], ["订单口径总销量", formatNumber(summary.total_volume_liters) + " 升"], ["班报口径总销量", formatNumber(comparison.meter_gross_volume) + " 升"]].map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
      actions: [todayWorkflowAction("workflow-show-full-shift", "重新打开油交接班表", "secondary-button"), todayWorkflowAction("workflow-confirm-result", "确认班报核对结果")],
    };
  }
  var missingRequirements = (payload?.supplement_requirements || []).filter(function filterMissing(item) { return item.status === "missing"; });
  var quickDetailMissing = missingRequirements.some(function isQuickDetail(item) { return item.key === "price_detail"; });
  var actions = [];
  if (quickDetailMissing) actions.push(todayWorkflowAction("workflow-open-today-price-detail", "先在报表中补录与核对", "secondary-button"));
  if (missingRequirements.length && !quickDetailMissing) actions.push(todayWorkflowAction("workflow-open-supplements", "去报表预览补录", "secondary-button"));
  if (orderOnly) actions.push(todayWorkflowAction("workflow-upload-shift-report", "补传班报", "secondary-button"));
  actions.push(todayWorkflowAction("workflow-open-report-preview", "预览并生成报表"));
  return {
    title: "生成今天的经营报表",
    description: orderOnly
      ? "本日暂不上传原班报；正式报表使用已核对的走字、回罐、单价和实际收款。以后补传班报后须重新核对。"
      : (missingRequirements.length ? `仍有 ${missingRequirements.length} 项补充信息未完成；可先补齐后再出报，或先生成并保留待录入提醒。` : "补充信息已完整，系统将生成销售日报、支付汇总和班报核对表。"),
    actions: actions,
  };
}

export function renderCurrentWorkflowTask(step, payload) {
  var taskModel = buildTodayWorkflowTask(step, payload, PetrolWorkflow.derive(payload));
  PetrolTodayWorkflowTask.render(taskModel);
  if (step === 2) renderWorkflowOrderContext(payload);
}

export async function navigateWorkflowStep(value, triggerButton) {
  const target = Number(value);
  if (!Number.isInteger(target) || target < 1 || target > 7 || todayState.handoverClosing) return false;
  if (target > 1 && !todayState.latestBusinessDayPayload?.summary) return false;
  const viewed = todayState.viewedWorkflowStep ?? PetrolWorkflow.derive(todayState.latestBusinessDayPayload).currentStep;
  if (target === viewed && (todayState.shiftDetailOpen ? target === 5 : target !== 5)) return true;
  const release = beginTodayWorkflowAction(triggerButton);
  if (!release) return false;
  const scope = currentTodayHandoverScopeKey();
  todayState.workflowNavigating = true;
  try {
    if (!guardDailyPrices() || !guardDailyReturns() || !guardSalesWorkbench()) return false;
    if (todayState.shiftDetailOpen && !(await PetrolAppBridge.closeTodayHandover())) return false;
    if (scope !== currentTodayHandoverScopeKey()) return false;
    todayState.viewedWorkflowStep = target;
    // Explicit step selection owns opening the report; suppress the first-arrival callback.
    todayState.reportEntryScope = scope;
    todayState.shiftDetailOpen = false;
    renderTodayWorkspace(todayState.latestBusinessDayPayload);
    if (target === 5 && (await PetrolAppBridge.openTodayPriceDetail()) === false) return false;
    requestAnimationFrame(() => el(target === 5 ? 'workflow-shift-detail' : 'workflow-current-task')?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
    return true;
  } finally {
    todayState.workflowNavigating = false;
    release();
  }
}

export function returnToPreviousWorkflowStep() {
  if (!guardDailyPrices() || !guardDailyReturns() || !guardSalesWorkbench()) return;
  var derived = PetrolWorkflow.derive(todayState.latestBusinessDayPayload);
  var currentStep = todayState.viewedWorkflowStep ?? derived.currentStep;
  if (currentStep <= 1) return;
  todayState.viewedWorkflowStep = currentStep - 1;
  var shiftDetail = el("workflow-shift-detail");
  todayState.shiftDetailOpen = false;
  renderTodayWorkspace(todayState.latestBusinessDayPayload);
  requestAnimationFrame(() => el("workflow-current-task")?.scrollIntoView({ block: "start", behavior: "smooth" }));
}

export function renderWorkflowProgress(state, viewedStep) {
  const labels = ["上传订单", "上传班报", "销售明细整理", "回罐核对", "表内补录与核对", "确认班报", "生成报表"];
  const items = labels.map(function createWorkflowProgressItem(label, index) {
    var stepNumber = index + 1;
    var skipped = Boolean(state.orderOnly) && (stepNumber === 2 || stepNumber === 6);
    var complete = !skipped && (stepNumber < state.currentStep || state.complete);
    var current = stepNumber === state.currentStep && !state.complete;
    return {
      step: stepNumber,
      label: label,
      skipped: skipped,
      complete: complete,
      current: current,
      viewing: stepNumber === (viewedStep ?? state.currentStep),
      available: stepNumber === 1 || state.currentStep > 1 || state.complete,
      status: skipped ? "已跳过" : (complete ? "已完成" : (current ? "当前步骤" : "等待")),
    };
  });
  PetrolTodayWorkflowProgress.render(items);
}

export function updateTodayNavigationStatus(state) {
  var completion = el("today-completion-status");
  var text = state.complete ? "今日已完成" : "进行到第 " + state.currentStep + " 步";
  updateGlobalNav({ todayStatus: text });
  todayState.completionStatus = text;
}

export function renderCompletedReportBand(report) {
  var names = {
    sales_daily: "销售日报",
    payment_detail: "支付汇总",
    shift_handover: "班报核对表",
  };
  if (PetrolCompletedReportList) PetrolCompletedReportList.render(Object.keys(report.files || {}).map(function completedReportModel(type) {
    return { type: type, label: names[type] || type, filename: report.files[type].filename };
  }));
}

export function renderCompletedDashboard(payload) {
  var orderOnly = payload && payload.shift_report_mode === "skipped";
  if (PetrolCompletedSummary) PetrolCompletedSummary.render({
    date: payload.business_date || "",
    completion: payload.latest_report?.formal_generated ? "报表已生成" : "报表已生成 · 资料待完善",
    confirmation: orderOnly ? "班报未上传 · 可随时补传" : payload.business_day_status === "confirmed" ? "班报核对已确认" : "班报待核对",
    orderOnly: orderOnly,
  });
  renderCompletedReportBand(payload.latest_report || { files: {} });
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
  var state = PetrolWorkflow.derive(payload);
  var workflowStep = todayState.viewedWorkflowStep === null ? state.currentStep : todayState.viewedWorkflowStep;
  var workflowVisible = state.mode !== "dashboard" || todayState.viewedWorkflowStep !== null;
  var dateLabel = el("today-business-date");
  todayState.dateLabel = payload && payload.business_date
    ? "业务日 " + payload.business_date
    : "当前业务日";
  renderWorkflowProgress(state, todayState.viewedWorkflowStep);
  updateTodayNavigationStatus(state);
  todayState.workflowVisible = workflowVisible;
  todayState.workflowStep = workflowStep;
  renderTodayDashboardEntry(payload, workflowVisible);
  if (!workflowVisible) {
    renderCompletedDashboard(payload);
    return;
  }
  renderCurrentWorkflowTask(workflowStep, payload);
  // First arrival at step 5 opens the report itself. Returning to the task
  // deliberately keeps the task visible until the user opens it again.
  const reportScope = currentTodayHandoverScopeKey();
  if (workflowStep === 5 && globalNavState.activeView === 'today' && todayState.reportEntryScope !== reportScope) {
    todayState.reportEntryScope = reportScope;
    requestAnimationFrame(() => {
      if (currentTodayHandoverScopeKey() === reportScope && globalNavState.activeView === 'today') PetrolAppBridge?.openTodayPriceDetail?.();
    });
  }
}

export async function advanceWorkflowView(triggerButton) {
  if (todayState.handoverClosing) return;
  if (!guardDailyPrices() || !guardDailyReturns() || !guardSalesWorkbench()) return;
  const releaseAction = beginTodayWorkflowAction(triggerButton);
  if (!releaseAction) return;
  const actionScope = currentTodayHandoverScopeKey();
  try {
    var state = PetrolWorkflow.derive(todayState.latestBusinessDayPayload);
    var step = todayState.viewedWorkflowStep ?? state.currentStep;
    const readiness = todayState.latestBusinessDayPayload?.report_readiness;
    if (step >= 7) {
      todayState.viewedWorkflowStep = null;
      renderTodayWorkspace(todayState.latestBusinessDayPayload);
      return;
    }
    if (step === 5 && !state.orderOnly && !readiness?.generated_financial_rule_version?.startsWith('pump-settlement-')) {
      var resolution = await requestTodayPriceDetailResolution(todayState.latestBusinessDayPayload?.business_date);
      if (resolution === "return") {
        await PetrolAppBridge.openTodayPriceDetail();
        return;
      }
      if (resolution === "stale") return;
    }
    if (currentTodayHandoverScopeKey() !== actionScope) return;
    todayState.viewedWorkflowStep = state.orderOnly && step === 5 ? 7 : step + 1;
    renderTodayWorkspace(todayState.latestBusinessDayPayload);
  } finally {
    releaseAction();
  }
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
