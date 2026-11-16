import { registerAction, pendingActions } from "../ui-actions.js";
import { requestDecision } from "../decision-dialog.js";
import { nextTick, reactive } from "vue";
import { navigation, commitView, views } from "../navigation.js";
import { todayState, loadDashboardDay, renderDashboardPayload, returnToPreviousWorkflowStep, navigateWorkflowStep, triggerDownload, renderTodayWorkspace, advanceWorkflowView, skipShiftReport, setShiftFeedback, confirmShiftReport } from "./today.js";
import { historyState, loadBusinessDayHistory, renderHistorySection, openHistoricalBusinessDay, deleteHistoricalSourceBatch } from "./history.js";
import { settingsState, switchActiveStation, settingsMapRows, markStationSettingsDirty, loadStationSettings, setStationManageStatus, addStation, deleteStation, openDataDir, createFullBackup, saveStationSettings, discardStationSettings, rebuildBusinessDaysIsOpen, trapRebuildBusinessDaysFocus, openRebuildBusinessDaysDialog, closeRebuildBusinessDaysDialog, rebuildOrderBusinessDays } from "./settings.js";
import { analysisState, analyticsV2, renderAnalyticsTrend, renderAnalyticsTrendSelection, renderAnalyticsMonthlyTrend, renderCustomerActionTabs, loadAnalyticsCustomers, closeCustomerLookup, closeCustomerPlatformAccounts, loadAnalyticsDashboard, loadCustomerAnalysisView, closeCustomerOperationDialog, openCustomerOperationDialog, selectAnalyticsCustomer, resetAnalyticsForStationSwitch } from "./analysis.js";
import { importsState, smartImportIsOpen, trapSmartImportFocus, openSmartImportPicker, cancelSmartImportPreview, updateSmartImportConfirmState, previewSmartImportFiles, commitSmartImportPreview } from "./imports.js";
import { PetrolAppBridge } from "../app-context.js";
import { PetrolGlobalNavigation } from "../global-navigation.js";
import { PetrolHistoryPage } from "../history-page.js";
import { PetrolOperationLog } from "../operation-log.js";
import { PetrolSmartImportPreviewList } from "../smart-import-preview-list.js";
import { PetrolSupplementEditor } from "../supplement-editor.js";
import { PetrolStationAPI } from "../api.js";
import { PetrolAnalyticsUI } from "../analytics-ui.js";
import { notify as showToast } from "../notifications.js";

// State owned by the shell page/controller, never a process-global store.
export const shellState = reactive({});

shellState.activeBusinessDate = null;

export function activeStationName() {
  return (PetrolAppBridge && typeof PetrolAppBridge.getStationName === "function" && PetrolAppBridge.getStationName()) || "";
}

shellState.stationSwitchIntentEpoch = 0;

shellState.stationSwitchEpoch = 0;

shellState.dayRequestEpoch = 0;

export function beginDayRequestEpoch() {
  shellState.dayRequestEpoch += 1;
  return shellState.dayRequestEpoch;
}

shellState.stationSwitchInFlight = false;

shellState.stationSwitchTarget = "";

export function resetHistoryForStationSwitch() {
  PetrolHistoryPage.resetForStation();
  historyState.historyDetailRequestToken += 1;
  historyState.historicalBusinessDayPayload = null;
  const detail = el("history-day-detail");
  const corrections = el("history-correction-tools");
  historyState.detailOpen = false;
  historyState.section = "";
}

export function resetStationScopedUi(stationName) {
  todayState.confirmedByDraft = "";
  todayState.shiftConfirmedBy = {};
  if (PetrolSupplementEditor && typeof PetrolSupplementEditor.resetForStation === "function") {
    PetrolSupplementEditor.resetForStation(stationName);
  }
  resetHistoryForStationSwitch();
  resetAnalyticsForStationSwitch();
  window.dispatchEvent(new CustomEvent("petrol:station-changed", { detail: { stationName } }));
}

export const money = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });

export const palette = ["#1677e8", "#10a7a0", "#23c782", "#f5bd18", "#ff8a18", "#e43d2f", "#7b61ff", "#6f7d78"];

export const validViews = views;

export function el(id) {
  return document.getElementById(id);
}

export function globalNav() {
  return PetrolGlobalNavigation;
}

export function updateGlobalNav(patch) {
  globalNav().setState(patch);
}

export function globalNavState() {
  return globalNav().getState();
}

export function smartImportOwner() {
  return typeof window !== "undefined" ? PetrolSmartImportPreviewList || null : null;
}

export function smartImportHasPreview() {
  const owner = smartImportOwner();
  return Boolean(owner && typeof owner.hasPreview === "function" && owner.hasPreview());
}

export function smartImportIsCommitting() {
  const owner = smartImportOwner();
  return Boolean(owner && typeof owner.isCommitting === "function" && owner.isCommitting());
}

export function smartImportIsCommitted() {
  const owner = smartImportOwner();
  return Boolean(owner && typeof owner.isCommitted === "function" && owner.isCommitted());
}

export function smartImportCurrentMode() {
  const owner = smartImportOwner();
  return owner && typeof owner.getMode === "function" ? owner.getMode() : "order";
}

export function friendlyErrorMessage(error) {
  const message = String(error?.message || "").trim();
  if (!message || /^\d{3}\b/.test(message) || /Traceback|\w+Error:/.test(message)) {
    return "操作未成功，请检查数据后重试。";
  }
  return message;
}

export function toastError(prefix, error) {
  showToast("error", `${prefix || ""}${friendlyErrorMessage(error)}`);
}

export async function withButtonLoading(button, task) {
  const id = button?.id;
  if (id && pendingActions[id]) return;
  if (id) pendingActions[id] = true;
  try { return await task(); } finally { if (id) pendingActions[id] = false; }
}

export function num(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function openGlobalNav() {
  updateGlobalNav({ drawerOpen: true });
}

export function closeGlobalNav() {
  updateGlobalNav({ drawerOpen: false });
}

export const previewDraftGuards = new Set();

shellState.draftNavigationPending = false;

export const todayPriceDetailLaterChoices = new Set();

shellState.pendingTodayPriceDetailResolution = null;

shellState.activeTodayWorkflowAction = null;

export function currentDraftNavigationScope() {
  return navigation.view || "global";
}

export function todayHandoverScopeKey(businessDate, stationName) {
  const station = stationName || settingsState.stationSettings?.active_station || "";
  return `${station}\u0000${businessDate || ""}`;
}

export function currentTodayHandoverScopeKey() {
  return todayHandoverScopeKey(shellState.activeBusinessDate || todayState.latestBusinessDayPayload?.business_date || "");
}

export function beginTodayWorkflowAction(triggerButton) {
  if (shellState.activeTodayWorkflowAction) return null;
  // A primitive keeps its identity when stored in Vue's reactive shell state.
  const token = Symbol("today-workflow-action");
  const triggerId = triggerButton?.id;
  shellState.activeTodayWorkflowAction = token;
  if (triggerId) pendingActions[triggerId] = true;
  return () => {
    if (shellState.activeTodayWorkflowAction !== token) return;
    shellState.activeTodayWorkflowAction = null;
    if (triggerId) pendingActions[triggerId] = false;
  };
}

export function invalidateTodayPriceDetailResolution() {
  shellState.pendingTodayPriceDetailResolution?.finish("stale");
}

export async function guardPreviewNavigation(scope = currentDraftNavigationScope()) {
  if (shellState.draftNavigationPending) return false;
  shellState.draftNavigationPending = true;
  try {
    for (const registration of previewDraftGuards) {
      // Scope follows the page being left; active checks also cover nested/hidden mounts.
      if (registration.scope !== "global" && registration.scope !== scope) continue;
      if (registration.isActive && !registration.isActive()) continue;
      if (!(await registration.guard())) return false;
    }
    return true;
  } finally { shellState.draftNavigationPending = false; }
}

export function registerDraftGuard(guard, options = {}) {
  if (typeof guard !== "function") return () => {};
  const owner = options.owner || guard;
  for (const registration of previewDraftGuards) {
    if (registration.owner === owner) previewDraftGuards.delete(registration);
  }
  const registration = {
    owner,
    scope: options.scope || "global",
    isActive: typeof options.isActive === "function" ? options.isActive : null,
    guard,
  };
  previewDraftGuards.add(registration);
  return () => previewDraftGuards.delete(registration);
}

export function askTodayPriceDetailLater(businessDate) {
  // 多个业务入口可能同时询问同一份缺失数据；同一站点、业务日共用一个决定。
  const acknowledgementKey = todayHandoverScopeKey(businessDate);
  if (shellState.pendingTodayPriceDetailResolution?.key === acknowledgementKey) {
    return shellState.pendingTodayPriceDetailResolution.promise;
  }
  invalidateTodayPriceDetailResolution();
  let resolvePromise;
  const entry = {
    key: acknowledgementKey,
    promise: new Promise((resolve) => { resolvePromise = resolve; }),
    settled: false,
    finish: null,
  };
  const decision = requestDecision({
    className: "workflow-price-detail-dialog", title: "快报明细尚未填写",
    text: `${businessDate || "当前业务日"} 的快报单价明细尚未保存。该数据来自人工油交接班记录，可现在返回填写，也可稍后处理。`,
    note: "稍后处理不会写入零值或改变待补录状态。", cancel: "return", actionsClass: "workflow-price-detail-actions",
    buttons: [{ value: "return", label: "返回填写", className: "primary-button" }, { value: "later", label: "稍后处理", className: "secondary-button" }],
  });
  entry.finish = (choice) => {
    if (entry.settled) return;
    entry.settled = true;
    if (shellState.pendingTodayPriceDetailResolution?.promise === entry.promise) shellState.pendingTodayPriceDetailResolution = null;
    const scopedChoice = choice === "stale" || currentTodayHandoverScopeKey() !== acknowledgementKey ? "stale" : choice;
    if (scopedChoice === "later" && businessDate) todayPriceDetailLaterChoices.add(acknowledgementKey);
    decision.finish(scopedChoice);
    resolvePromise(scopedChoice);
  };
  shellState.pendingTodayPriceDetailResolution = entry;
  decision.promise.then(entry.finish);
  return entry.promise;
}

export function requestTodayPriceDetailResolution(businessDate, statusOverride) {
  if (todayState.latestBusinessDayPayload?.report_readiness?.generated_financial_rule_version?.startsWith("pump-settlement-")) return Promise.resolve("later");
  const date = businessDate || todayState.latestBusinessDayPayload?.business_date || shellState.activeBusinessDate;
  const requirement = (todayState.latestBusinessDayPayload?.supplement_requirements || [])
    .find((item) => item.key === "price_detail");
  const acknowledgementKey = todayHandoverScopeKey(date);
  const status = statusOverride || requirement?.status;
  if (shellState.pendingTodayPriceDetailResolution && shellState.pendingTodayPriceDetailResolution.key !== acknowledgementKey) {
    invalidateTodayPriceDetailResolution();
  }
  if (status !== "missing") {
    if (shellState.pendingTodayPriceDetailResolution?.key === acknowledgementKey) {
      shellState.pendingTodayPriceDetailResolution.finish("complete");
    }
    todayPriceDetailLaterChoices.delete(acknowledgementKey);
    return "complete";
  }
  if (todayPriceDetailLaterChoices.has(acknowledgementKey)) return "later";
  return askTodayPriceDetailLater(date);
}

export function askUnsavedPreview() {
  return requestDecision({
    className: "preview-unsaved-dialog", title: "有未保存修改",
    text: "保存后继续，或放弃本次修改。取消将留在当前业务日和站点。", cancel: "cancel", focusLast: true,
    buttons: [{ value: "save", label: "保存并继续" }, { value: "discard", label: "放弃修改" }, { value: "cancel", label: "取消" }],
  }).promise;
}

export async function selectPreviewBusinessDate(businessDate) {
  if (!businessDate) return false;
  const restoreDaySelector = () => {
    updateGlobalNav({ activeBusinessDate: shellState.activeBusinessDate || "" });
  };
  if (!(await guardPreviewNavigation())) {
    restoreDaySelector();
    return false;
  }
  // 用户已通过离开守卫并明确切日：关闭旧业务日的待决提示，避免旧选择作用于新日。
  if (businessDate !== shellState.activeBusinessDate) invalidateTodayPriceDetailResolution();
  // 本次切日意图代次：守卫通过后即确立，便于识别已被更新选择取代的在途请求。
  const epoch = shellState.stationSwitchEpoch;
  const dayEpoch = beginDayRequestEpoch();
  const attemptStale = () => epoch !== shellState.stationSwitchEpoch || dayEpoch !== shellState.dayRequestEpoch;
  try {
    const loaded = await loadDashboardDay(businessDate, dayEpoch);
    if (!loaded) {
      // 过期成功/过期失败都会返回 false：已被更新的选择取代时静默退出，不恢复下拉。
      if (attemptStale()) return false;
      // 切站期间旧响应被作废：切换未发生，恢复下拉显示。
      restoreDaySelector();
      return false;
    }
    window.dispatchEvent(new CustomEvent("petrol:business-day-changed", { detail: { businessDate } }));
    return true;
  } catch (error) {
    // 本请求已被更新的选择取代：过期错误静默退出，不得恢复下拉或重载旧日而干扰新加载。
    if (attemptStale()) return false;
    // 渲染在提交业务日之前抛错：旧业务日仍未提交、保持有效，先恢复下拉。
    restoreDaySelector();
    // 渲染可能已部分执行（内存状态与 DOM 已被改写）：重新加载旧业务日，
    // 完整恢复界面内容与内存状态；持久故障时尽力而为，保留失败提示。
    try {
      if (shellState.activeBusinessDate) await loadDashboardDay(shellState.activeBusinessDate);
      else renderDashboardPayload(null);
    } catch (ignored) {
      // 恢复也失败：不再追加提示，避免连续弹错。
    }
    toastError("业务日切换失败：", error);
    return false;
  }
}

export async function showView(view, updateUrl) {
  if (navigation.traversing && updateUrl !== false) return false;
  var targetView = validViews.has(view) ? view : "today";
  var currentView = navigation.view;
  if (!(await guardPreviewNavigation(currentView || "global"))) return false;
  const intent = (shellState.viewRequestEpoch || 0) + 1;
  shellState.viewRequestEpoch = intent;
  const stationEpoch = shellState.stationSwitchEpoch;
  if (targetView === "today" && currentView !== "today" && shellState.activeBusinessDate) {
    try { if (await loadDashboardDay(shellState.activeBusinessDate) === false) return false; }
    catch (error) { if (intent === shellState.viewRequestEpoch) toastError("今日工作刷新失败：", error); }
  }
  if (intent !== shellState.viewRequestEpoch || stationEpoch !== shellState.stationSwitchEpoch) return false;
  commitView(targetView, updateUrl);
  updateGlobalNav({ activeView: targetView });
  await nextTick();
  if (intent !== shellState.viewRequestEpoch) return false;
  if (targetView === "history" && typeof loadBusinessDayHistory === "function") loadBusinessDayHistory();
  if (targetView === "settings") loadStationSettings();
  // 两个分析页分别按需加载，避免今日工作链路请求分析接口。
  if (targetView === "analytics") loadAnalyticsDashboard();
  if (targetView === "customer-analysis") loadCustomerAnalysisView();
  if (targetView === "report-preview") {
    window.dispatchEvent(new CustomEvent("petrol:report-preview-activate", {
      detail: { businessDate: shellState.activeBusinessDate },
    }));
  }
}


export function reportHistoryRows(payload) {
  return Array.isArray(payload?.reports) ? payload.reports : [];
}

export function operationLogRows(payload) {
  return Array.isArray(payload?.operations) ? payload.operations : [];
}


export function setMessage(type, text) { todayState.messageType = type || ""; todayState.message = text || ""; }

export function logOperation(title, detail) {
  PetrolOperationLog.prepend({ title: String(title || "操作"), detail: String(detail || "") });
}


export async function fetchJson(url, options) {
  return PetrolStationAPI.request(url, options);
}

export const QUICK_PROBE_TIMEOUT_MS = 15000;

export async function checkHealth() {
  try {
    const info = await fetchJson("/api/health", { timeout: QUICK_PROBE_TIMEOUT_MS });
    updateGlobalNav({ healthText: "本地数据 · 正常", appVersion: typeof info?.version === 'string' ? info.version : '',
      buildId: typeof info?.build_id === 'string' ? info.build_id : '', versionLoaded: true });
  } catch {
    updateGlobalNav({ healthText: "本地数据 · 未连接" });
  }
}

export function bindEvents() {
  registerAction('[data-target-view]', event => {
    const target = event.currentTarget.dataset.targetView;
    if (target === 'analytics') analysisState.analyticsDashboardTab = 'today';
    closeGlobalNav(); showView(target);
  });
  const shell = globalNav();
  // Vue 外壳负责抽屉与顶栏的渲染和事件；这里只注册业务回调。
  shell.onNavigate(async (view) => {
    closeGlobalNav();
    if (view === 'forms') {
      if (await showView('today') === false) return;
      if (todayState.latestBusinessDayPayload?.summary) await navigateWorkflowStep(5);
      else el('workflow-order-upload')?.focus();
      return;
    }
    if (view === 'today' && todayState.shiftDetailOpen) {
      if (await PetrolAppBridge.closeTodayHandover() === false) return;
    }
    return showView(view);
  });
  shell.onBusinessDayChange((value) => {
    return selectPreviewBusinessDate(value);
  });
  shell.onStationChange((name) => switchActiveStation(name));
  registerAction("#workflow-order-upload", async (event) => {
    if (event.currentTarget) {
      openSmartImportPicker(el("workflow-order-upload"), "order");
    }
  });
  registerAction("#workflow-order-drop", async (event) => {
    const files = event.dataTransfer?.files;
    if (!files?.length || smartImportIsOpen()) return;
    const owner = smartImportOwner();
    if (!owner?.preparePicker(el('workflow-order-upload'), 'order')) return;
    try { await previewSmartImportFiles(files, 'order'); }
    catch (error) { toastError('文件识别失败：', error); }
  });
  registerAction("#top-new-business-day", async (event) => {
    if (event.currentTarget) {
      openSmartImportPicker(el("top-new-business-day"), "order");
    }
  });
  registerAction("#workflow-shift-upload", async (event) => {
    if (event.currentTarget) {
      openSmartImportPicker(el("workflow-shift-upload"), "shift_report");
    }
  });
  registerAction("#completed-upload-shift-report", async (event) => {
    if (event.currentTarget) {
      openSmartImportPicker(el("completed-upload-shift-report"), "shift_report");
    }
  });
  registerAction("#workflow-skip-shift-report", async (event) => {
    if (event.currentTarget) {
      withButtonLoading(el("workflow-skip-shift-report"), skipShiftReport).catch(function handle(error) {
        toastError("登记暂不上传班报失败：", error);
      });
    }
  });
  registerAction("#workflow-open-supplements", async (event) => {
    if (event.currentTarget) {
      showView("report-preview");
    }
  });
  registerAction("#workflow-open-today-price-detail", async (event) => {
    if (event.currentTarget) {
      await PetrolAppBridge.openTodayPriceDetail();
    }
  });
  registerAction("#workflow-show-full-shift", async (event) => {
    if (event.currentTarget) {
      var shiftDetail = el("workflow-shift-detail");
      todayState.shiftDetailOpen = true;
      window.dispatchEvent(new CustomEvent("petrol:today-handover-activate", { detail: { businessDate: shellState.activeBusinessDate, section: "guns" } }));
    }
  });
  registerAction("#workflow-hide-full-shift", async (event) => {
    if (event.currentTarget) {
      await PetrolAppBridge.closeTodayHandover();
    }
  });
  registerAction("#workflow-confirm-result", async (event) => {
    if (event.currentTarget) {
      confirmShiftReport(event.currentTarget).catch(function handle(error) {
        toastError("确认失败：", error);
      });
    }
  });
  registerAction("#workflow-acknowledge-difference", async (event) => {
    if (event.currentTarget || event.currentTarget) {
      await advanceWorkflowView(event.currentTarget);
    }
  });
  registerAction("#workflow-review-complete", async (event) => {
    if (event.currentTarget || event.currentTarget) {
      await advanceWorkflowView(event.currentTarget);
    }
  });
  registerAction("#workflow-return-previous-step", async (event) => {
    if (event.currentTarget) returnToPreviousWorkflowStep();
  });
  registerAction("[data-workflow-jump]", async (event) => {
    try { await navigateWorkflowStep(event.currentTarget.dataset.workflowJump, event.currentTarget); }
    catch (error) { toastError("步骤切换失败：", error); }
  });
  registerAction("#workflow-continue-next-step", async (event) => {
    if (event.currentTarget) await advanceWorkflowView(event.currentTarget);
  });
  registerAction("#workflow-open-report-preview", async (event) => {
    if (event.currentTarget) showView("report-preview");
  });
  registerAction("[data-report-download]", async (event) => {
    const completedReportDownload = event.currentTarget;
if (completedReportDownload) {
      triggerDownload(completedReportDownload.dataset.reportDownload, completedReportDownload.dataset.reportFilename)
        .catch((error) => toastError("报表下载失败：", error));
    }
  });
  registerAction("#completed-regenerate", async (event) => {
    if (event.currentTarget) {
      showView("report-preview");
    }
  });
  registerAction("#return-to-workflow", async (event) => {
    if (event.currentTarget) {
      todayState.viewedWorkflowStep = 1;
      renderTodayWorkspace(todayState.latestBusinessDayPayload);
    }
  });
  registerAction("#workflow-return-to-completed", async (event) => {
    if (event.currentTarget) {
      todayState.viewedWorkflowStep = null;
      renderTodayWorkspace(todayState.latestBusinessDayPayload);
    }
  });
  registerAction("[data-history-date]", async (event) => {
    const historyDay = event.currentTarget;
if (historyDay) {
      openHistoricalBusinessDay(historyDay.dataset.historyDate).catch(function handle(error) {
        toastError("历史业务日加载失败：", error);
      });
    }
  });
  registerAction("[data-history-section]", async (event) => {
    const historySection = event.currentTarget;
if (historySection && historyState.historicalBusinessDayPayload) {
      if (historySection.dataset.historySection !== "corrections" && historyState.section === "corrections"
          && PetrolSupplementEditor?.guardNavigation
          && !(await PetrolSupplementEditor.guardNavigation())) return;
      renderHistorySection(historySection.dataset.historySection, historyState.historicalBusinessDayPayload);
    }
  });
  registerAction("#history-back", async (event) => {
    if (event.currentTarget) {
      if (PetrolSupplementEditor?.guardNavigation
          && !(await PetrolSupplementEditor.guardNavigation())) return;
      historyState.historyDetailRequestToken += 1;
      historyState.historicalBusinessDayPayload = null;
      historyState.detailOpen = false;
      if (PetrolHistoryPage) PetrolHistoryPage.showList();
      historyState.section = "";
    }
  });
  registerAction("[data-history-delete-source]", async (event) => {
    const historyDeleteSource = event.currentTarget;
if (historyDeleteSource) {
      deleteHistoricalSourceBatch(historyDeleteSource.dataset.historyDeleteSource).catch(function handle(error) {
        toastError("删除失败：", error);
      });
    }
  });
  registerAction("#shift-upload-trigger", async (event) => {
    if (event.currentTarget) openSmartImportPicker(el("shift-upload-trigger"), "shift_report");
  });
  registerAction("#workflow-upload-shift-report", async (event) => {
    if (event.currentTarget) openSmartImportPicker(el("workflow-upload-shift-report"), "shift_report");
  });
  registerAction("#add-station", async (event) => {
    if (event.currentTarget) addStation().catch((error) => setStationManageStatus(`新增站点失败：${error.message}`));
  });
  registerAction("[data-delete-station]", async (event) => {
    const deleteStationButton = event.currentTarget;
if (deleteStationButton) deleteStation(deleteStationButton.dataset.deleteStation);
  });
  registerAction("#save-station-settings", async (event) => {
    if (event.currentTarget) {
      withButtonLoading(el("save-station-settings"), saveStationSettings).catch((error) => {
        const statusField = "status";
        settingsState[statusField] = `保存配置失败：${error.message}`;
        toastError("保存配置失败：", error);
      });
    }
  });
  registerAction("#discard-station-settings", async (event) => {
    if (event.currentTarget) {
      discardStationSettings().catch((error) => {
        const statusField = "status";
        settingsState[statusField] = `放弃修改失败：${friendlyErrorMessage(error)}`;
        toastError("放弃修改失败：", error);
      });
    }
  });
  registerAction("#rebuild-order-business-days", async (event) => {
    if (event.currentTarget) openRebuildBusinessDaysDialog();
  });
  registerAction("#rebuild-business-days-cancel", async (event) => {
    if (event.currentTarget || event.currentTarget || event.currentTarget) closeRebuildBusinessDaysDialog();
  });
  registerAction("#rebuild-business-days-close", async (event) => {
    if (event.currentTarget || event.currentTarget || event.currentTarget) closeRebuildBusinessDaysDialog();
  });
  registerAction("#rebuild-business-days-backdrop", async (event) => {
    if (event.currentTarget || event.currentTarget || event.currentTarget) closeRebuildBusinessDaysDialog();
  });
  registerAction("#rebuild-business-days-confirm", async (event) => {
    if (event.currentTarget) rebuildOrderBusinessDays();
  });
  registerAction("#open-data-dir", async (event) => {
    if (event.currentTarget) {
      openDataDir().catch((error) => {
        const statusField = "dataStatus";
        settingsState[statusField] = `打开数据目录失败：${error.message}`;
        toastError("打开数据目录失败：", error);
      });
    }
  });
  registerAction("#create-full-backup", async (event) => {
    if (event.currentTarget) {
      createFullBackup().catch((error) => {
        const statusField = "dataStatus";
        settingsState[statusField] = `创建完整恢复点失败：${friendlyErrorMessage(error)}`;
        toastError("创建完整恢复点失败：", error);
      });
    }
  });
  registerAction("#add-settings-gun", async (event) => {
    if (event.currentTarget && settingsState.stationSettings) {
      settingsState.stationSettings.gun_map = [...(settingsState.stationSettings.gun_map || []), { gun_no: "", oil: "92#" }];
      settingsMapRows("gun", settingsState.stationSettings.gun_map);
      markStationSettingsDirty();
    }
  });
  registerAction("#add-settings-tank", async (event) => {
    if (event.currentTarget && settingsState.stationSettings) {
      settingsState.stationSettings.tank_map = [...(settingsState.stationSettings.tank_map || []), { tank_no: "", oil: "92#" }];
      settingsMapRows("tank", settingsState.stationSettings.tank_map);
      markStationSettingsDirty();
    }
  });
  registerAction("[data-remove-settings-map]", async (event) => {
    const removeSettingsMap = event.currentTarget;
if (removeSettingsMap && settingsState.stationSettings) {
      const key = removeSettingsMap.dataset.removeSettingsMap === "gun" ? "gun_map" : "tank_map";
      settingsState.stationSettings[key].splice(Number(removeSettingsMap.dataset.settingsIndex), 1);
      settingsMapRows(removeSettingsMap.dataset.removeSettingsMap, settingsState.stationSettings[key]);
      markStationSettingsDirty();
    }
  });
  registerAction("[data-analytics-business-date]", async (event) => {
    const analyticsBusinessDay = event.currentTarget;
if (analyticsBusinessDay) {
      const businessDate = analyticsBusinessDay.dataset.analyticsBusinessDate;
      selectPreviewBusinessDate(businessDate)
        .then((changed) => { if (changed) showView("today"); })
        .catch((error) => toastError("业务日打开失败：", error));
    }
  });
  registerAction("[data-analytics-trend-date]", async (event) => {
    const analyticsTrendDay = event.currentTarget;
if (analyticsTrendDay) {
      analysisState.analyticsSelectedTrendDate = analyticsTrendDay.dataset.analyticsTrendDate || "";
      if (analysisState.analyticsOverviewPayload) renderAnalyticsTrend(el("analytics-trend-chart"), analysisState.analyticsOverviewPayload.daily_series, analysisState.analyticsActiveMetric);
      renderAnalyticsTrendSelection(analysisState.analyticsSelectedTrendDate);
    }
  });
  registerAction("[data-analytics-month]", async (event) => {
    const analyticsMonth = event.currentTarget;
if (analyticsMonth && !analyticsMonth.disabled) {
      analysisState.analyticsSelectedMonth = analyticsMonth.dataset.analyticsMonth || "";
      if (analysisState.analyticsOverviewPayload) renderAnalyticsMonthlyTrend(analysisState.analyticsOverviewPayload);
    }
  });
  registerAction("[data-customer-action]", async (event) => {
    const customerActionTab = event.currentTarget;
if (customerActionTab) {
      PetrolAnalyticsUI.setAction(analyticsV2, customerActionTab.dataset.customerAction);
      const intelligence = analysisState.analyticsOverviewPayload?.customer_intelligence || {};
      renderCustomerActionTabs({ ...(intelligence.action_summary || {}), __total: Number(intelligence.model?.personal_customer_count || 0) });
      loadAnalyticsCustomers();
    }
  });
  registerAction("[data-customer-operation]", async (event) => {
    const customerOperation = event.currentTarget;
if (customerOperation) openCustomerOperationDialog(customerOperation.dataset.customerOperation);
  });
  registerAction("[data-analytics-customer-id]", async (event) => {
    const analyticsCustomer = event.currentTarget;
if (analyticsCustomer) selectAnalyticsCustomer(analyticsCustomer.dataset.analyticsCustomerId);
  });
  registerAction("[data-analytics-retry]", async (event) => {
    const analyticsRetry = event.currentTarget;
if (analyticsRetry) {
      if (analyticsRetry.dataset.analyticsRetry === "customers") loadAnalyticsCustomers();
      else loadAnalyticsDashboard();
    }
  });
  registerAction("#smart-import-close", async (event) => {
    if (event.currentTarget || event.currentTarget || event.currentTarget) cancelSmartImportPreview();
  });
  registerAction("#smart-import-cancel", async (event) => {
    if (event.currentTarget || event.currentTarget || event.currentTarget) cancelSmartImportPreview();
  });
  registerAction("#smart-import-backdrop", async (event) => {
    if (event.currentTarget || event.currentTarget || event.currentTarget) cancelSmartImportPreview();
  });
  registerAction("#smart-import-confirm", async (event) => {
    if (event.currentTarget) commitSmartImportPreview().catch((error) => {
      const status = el("smart-import-status");
      importsState.status = `导入未完成：${friendlyErrorMessage(error)}`;
      toastError("智能导入失败：", error);
    });
  });
  registerAction("#confirm-shift-report", async (event) => {
    if (event.currentTarget) {
      const button = el("confirm-shift-report");
      withButtonLoading(button, () => confirmShiftReport(button)).catch((error) => {
        setShiftFeedback(`班报确认失败：${error.message}`, "error");
        toastError("班报确认失败：", error);
      });
    }
  });

  registerAction('#smart-import-order-files', event => importPickedFiles(event, 'order'));
  registerAction('#smart-import-shift-files', event => importPickedFiles(event, 'shift_report'));
  document.addEventListener("keydown", (event) => {
    if (event.key === 'Tab' && globalNavState().drawerOpen) {
      const controls = Array.from(el('global-nav-drawer').querySelectorAll('button, [tabindex="0"]')).filter(node => !node.disabled && node.getClientRects().length);
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      return;
    }
    if (event.key === "Escape" && globalNavState().drawerOpen) {
      event.preventDefault();
      closeGlobalNav();
      return;
    }
    if (smartImportIsOpen()) {
      trapSmartImportFocus(event);
      if (event.key === "Escape" && !smartImportIsCommitting()) {
        event.preventDefault();
        cancelSmartImportPreview();
      }
      return;
    }
    if (rebuildBusinessDaysIsOpen()) {
      trapRebuildBusinessDaysFocus(event);
      if (event.key === "Escape" && !settingsState.rebuildBusinessDaysBusy) {
        event.preventDefault();
        closeRebuildBusinessDaysDialog();
      }
      return;
    }
    if (el("customer-platform-panel") && analysisState.platformOpen && event.key === "Escape") {
      event.preventDefault(); closeCustomerPlatformAccounts(); return;
    }
    if (el("customer-lookup-panel") && analysisState.lookupOpen && event.key === "Escape") {
      event.preventDefault(); closeCustomerLookup(); return;
    }
    if (el("customer-operation-dialog") && analysisState.operationOpen && event.key === "Escape") {
      event.preventDefault(); closeCustomerOperationDialog(); return;
    }
  });
  window.addEventListener("pagehide", () => {
    if (smartImportHasPreview() && !smartImportIsCommitted() && !smartImportIsCommitting()) cancelSmartImportPreview();
  });
}

function importPickedFiles(event, mode) {
  previewSmartImportFiles(event.currentTarget.files, mode).catch(error => {
    importsState.status = '文件识别失败：' + friendlyErrorMessage(error);
    toastError('文件识别失败：', error);
  });
  event.currentTarget.value = ''; // Reset a native file input so the same file can be selected again.
}
