let uploadId = null;
let activeBusinessDate = null;

function activeStationName() {
  return (window.PetrolAppBridge && typeof window.PetrolAppBridge.getStationName === "function" && window.PetrolAppBridge.getStationName()) || "";
}

let latestSummary = null;
let latestBusinessDayPayload = null;
let stationSettings = null;
let shiftConfirmedBy = {};
let stationSettingsDirty = false;
let stationSettingsSaving = false;
let stationSettingsLoadEpoch = 0;
let stationListRequestEpoch = 0;
let stationListSnapshot = [];
let operationLogRequestEpoch = 0;
let stationSwitchIntentEpoch = 0;
// 切站代次：每次发起站点切换自增，切站期间返回的旧站点响应一律作废，
// 避免旧请求晚到后覆盖新站点界面（慢请求/连续切站场景）。
let stationSwitchEpoch = 0;
// 业务日请求代次：每次发起业务日数据加载自增；同一站点内快速切换业务日时，
// 上一次业务的在途主请求与子请求一律作废。
let dayRequestEpoch = 0;

function beginDayRequestEpoch() {
  dayRequestEpoch += 1;
  return dayRequestEpoch;
}

// 切换互斥：进行中拒绝并发切换，防止两个 PUT 乱序提交与渲染。
let stationSwitchInFlight = false;
let stationSwitchTarget = "";
let rebuildBusinessDaysLastFocus = null;
let rebuildBusinessDaysBusy = false;
let rebuildBusinessDaysCompleted = false;
let viewedWorkflowStep = null;
let historicalBusinessDayPayload = null;
let historyDetailRequestToken = 0;

// 历史详情是页面局部选择，不得随着站点切换继续显示。代次递增同时作废在途详情。
function resetHistoryForStationSwitch() {
  historyDetailRequestToken += 1;
  historicalBusinessDayPayload = null;
  const detail = el("history-day-detail");
  const corrections = el("history-correction-tools");
  if (detail) detail.hidden = true;
  if (corrections) corrections.hidden = true;
}

// 站点已在服务端切换成功后，统一通知各页面清空站点作用域的局部状态。
// 这里不触碰 Vue 内部状态；补录、预览和历史 Vue 岛各自响应公共接口或语义事件。
function resetStationScopedUi(stationName) {
  if (window.PetrolSupplementEditor && typeof window.PetrolSupplementEditor.resetForStation === "function") {
    window.PetrolSupplementEditor.resetForStation(stationName);
  }
  resetHistoryForStationSwitch();
  resetAnalyticsForStationSwitch();
  window.dispatchEvent(new CustomEvent("petrol:station-changed", { detail: { stationName } }));
}

const money = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
const palette = ["#1677e8", "#10a7a0", "#23c782", "#f5bd18", "#ff8a18", "#e43d2f", "#7b61ff", "#6f7d78"];
const validViews = new Set([...document.querySelectorAll("[data-view]")].map((node) => node.dataset.view));
function el(id) {
  return document.getElementById(id);
}

// ===== 全局导航外壳（frontend/global-navigation.js 渲染）=====
// 顶部栏和抽屉均由 Vue 管理；app.js 只通过其公开状态接口协调流程。
function globalNav() {
  return window.PetrolGlobalNavigation;
}

function updateGlobalNav(patch) {
  globalNav().setState(patch);
}

function globalNavState() {
  return globalNav().getState();
}

// 智能导入的预览会话、文件选择与提交代次由 Vue 模块持有；app.js 只能经
// 这个公共契约读取快照或请求状态变更，不能再保留平行的页面状态。
function smartImportOwner() {
  return typeof window !== "undefined" ? window.PetrolSmartImportPreviewList || null : null;
}

function smartImportHasPreview() {
  const owner = smartImportOwner();
  return Boolean(owner && typeof owner.hasPreview === "function" && owner.hasPreview());
}

function smartImportIsCommitting() {
  const owner = smartImportOwner();
  return Boolean(owner && typeof owner.isCommitting === "function" && owner.isCommitting());
}

function smartImportIsCommitted() {
  const owner = smartImportOwner();
  return Boolean(owner && typeof owner.isCommitted === "function" && owner.isCommitted());
}

function smartImportCurrentMode() {
  const owner = smartImportOwner();
  return owner && typeof owner.getMode === "function" ? owner.getMode() : "order";
}

// ===== 统一 toast 反馈（Nielsen 1/9/10）：右上角浮层，成功绿/错误红/警告黄，3.5s 自动消失，最多堆叠 3 条 =====
function showToast(kind, message) {
  let root = el("toast-root");
  if (!root) {
    root = document.createElement("div");
    root.id = "toast-root";
    root.className = "toast-root";
    root.setAttribute("role", "status");
    root.setAttribute("aria-live", "polite");
    document.body.appendChild(root);
  }
  while (root.children.length >= 3) root.firstElementChild.remove();
  const icons = { success: "✓", error: "✕", warning: "!", info: "i" };
  const item = document.createElement("div");
  item.className = `toast ${kind || "info"}`;
  item.innerHTML = `<span class="toast-icon" aria-hidden="true">${icons[kind] || icons.info}</span><span class="toast-text"></span>`;
  item.querySelector(".toast-text").textContent = message || "";
  root.appendChild(item);
  setTimeout(() => {
    item.classList.add("leaving");
    setTimeout(() => item.remove(), 260);
  }, 3500);
}

// 后端 detail 已是中文；前端兜底，防止 HTTP 码/英文堆栈直接露出。
function friendlyErrorMessage(error) {
  const message = String(error?.message || "").trim();
  if (!message || /^\d{3}\b/.test(message) || /Traceback|\w+Error:/.test(message)) {
    return "操作未成功，请检查数据后重试。";
  }
  return message;
}

function toastError(prefix, error) {
  showToast("error", `${prefix || ""}${friendlyErrorMessage(error)}`);
}

// 异步操作主按钮 loading 态：禁用并显示“处理中…”，结束后还原。
async function withButtonLoading(button, task) {
  if (!button) return task();
  const originalText = button.textContent;
  button.disabled = true;
  button.textContent = "处理中…";
  try {
    return await task();
  } finally {
    button.disabled = false;
    button.textContent = originalText;
  }
}

function num(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function openGlobalNav() {
  updateGlobalNav({ drawerOpen: true });
}

function closeGlobalNav() {
  updateGlobalNav({ drawerOpen: false });
}

const previewDraftGuards = new Set();
let draftNavigationPending = false;
const todayPriceDetailLaterChoices = new Set();
let pendingTodayPriceDetailResolution = null;
let activeTodayWorkflowAction = null;
function currentDraftNavigationScope() {
  return document.querySelector(".view-panel.active")?.dataset.view || "global";
}
function todayHandoverScopeKey(businessDate, stationName) {
  const station = stationName || stationSettings?.active_station || "";
  return `${station}\u0000${businessDate || ""}`;
}
function currentTodayHandoverScopeKey() {
  return todayHandoverScopeKey(activeBusinessDate || latestBusinessDayPayload?.business_date || "");
}
function beginTodayWorkflowAction(triggerButton) {
  if (activeTodayWorkflowAction) return null;
  const token = {};
  const originalDisabled = triggerButton ? triggerButton.disabled : false;
  activeTodayWorkflowAction = token;
  if (triggerButton) triggerButton.disabled = true;
  return () => {
    if (activeTodayWorkflowAction !== token) return;
    activeTodayWorkflowAction = null;
    if (triggerButton?.isConnected) triggerButton.disabled = originalDisabled;
  };
}
function invalidateTodayPriceDetailResolution() {
  pendingTodayPriceDetailResolution?.finish("stale");
}
async function guardPreviewNavigation(scope = currentDraftNavigationScope()) {
  if (draftNavigationPending) return false;
  draftNavigationPending = true;
  try {
    for (const registration of previewDraftGuards) {
      // Scope follows the page being left; active checks also cover nested/hidden mounts.
      if (registration.scope !== "global" && registration.scope !== scope) continue;
      if (registration.isActive && !registration.isActive()) continue;
      if (!(await registration.guard())) return false;
    }
    return true;
  } finally { draftNavigationPending = false; }
}
function registerDraftGuard(guard, options = {}) {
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
function askTodayPriceDetailLater(businessDate) {
  // 多个业务入口可能同时询问同一份缺失数据；同一站点、业务日共用一个决定。
  const acknowledgementKey = todayHandoverScopeKey(businessDate);
  if (pendingTodayPriceDetailResolution?.key === acknowledgementKey) {
    return pendingTodayPriceDetailResolution.promise;
  }
  invalidateTodayPriceDetailResolution();
  let resolvePromise;
  const entry = {
    key: acknowledgementKey,
    promise: new Promise((resolve) => { resolvePromise = resolve; }),
    settled: false,
    finish: null,
  };
  const dialog = document.createElement("dialog");
  entry.dialog = dialog;
  entry.finish = (choice) => {
    if (entry.settled) return;
    entry.settled = true;
    if (pendingTodayPriceDetailResolution === entry) pendingTodayPriceDetailResolution = null;
    const scopedChoice = choice === "stale" || currentTodayHandoverScopeKey() !== acknowledgementKey
      ? "stale"
      : choice;
    if (scopedChoice === "later" && businessDate) todayPriceDetailLaterChoices.add(acknowledgementKey);
    if (dialog.open) dialog.close();
    dialog.remove();
    resolvePromise(scopedChoice);
  };
  pendingTodayPriceDetailResolution = entry;
  dialog.className = "workflow-price-detail-dialog";
  const title = document.createElement("h2");
  const text = document.createElement("p");
  const note = document.createElement("p");
  title.textContent = "快报明细尚未填写";
  text.textContent = `${businessDate || "当前业务日"} 的快报单价明细尚未保存。该数据来自人工油交接班记录，可现在返回填写，也可稍后处理。`;
  note.className = "workflow-price-detail-note";
  note.textContent = "稍后处理不会写入零值或改变待补录状态。";
  const actions = document.createElement("div");
  actions.className = "workflow-price-detail-actions";
  dialog.append(title, text, note);
  [["return", "返回填写"], ["later", "稍后处理"]].forEach(([choice, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.className = choice === "return" ? "primary-button" : "secondary-button";
    button.addEventListener("click", () => entry.finish(choice));
    actions.append(button);
  });
  dialog.append(actions);
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); entry.finish("return"); });
  document.body.append(dialog);
  dialog.showModal();
  dialog.querySelector("button")?.focus();
  return entry.promise;
}
function requestTodayPriceDetailResolution(businessDate, statusOverride) {
  const date = businessDate || latestBusinessDayPayload?.business_date || activeBusinessDate;
  const requirement = (latestBusinessDayPayload?.supplement_requirements || [])
    .find((item) => item.key === "price_detail");
  const acknowledgementKey = todayHandoverScopeKey(date);
  const status = statusOverride || requirement?.status;
  if (pendingTodayPriceDetailResolution && pendingTodayPriceDetailResolution.key !== acknowledgementKey) {
    invalidateTodayPriceDetailResolution();
  }
  if (status !== "missing") {
    if (pendingTodayPriceDetailResolution?.key === acknowledgementKey) {
      pendingTodayPriceDetailResolution.finish("complete");
    }
    todayPriceDetailLaterChoices.delete(acknowledgementKey);
    return "complete";
  }
  if (todayPriceDetailLaterChoices.has(acknowledgementKey)) return "later";
  return askTodayPriceDetailLater(date);
}
function askUnsavedPreview() {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "preview-unsaved-dialog";
    const title = document.createElement("h2");
    title.textContent = "有未保存修改";
    const text = document.createElement("p");
    text.textContent = "保存后继续，或放弃本次修改。取消将留在当前业务日和站点。";
    dialog.append(title, text);
    const finish = (choice) => { dialog.close(); dialog.remove(); resolve(choice); };
    [["save", "保存并继续"], ["discard", "放弃修改"], ["cancel", "取消"]].forEach(([choice, label]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.addEventListener("click", () => finish(choice));
      dialog.append(button);
    });
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); finish("cancel"); });
    document.body.append(dialog);
    dialog.showModal();
    dialog.querySelector("button:last-child").focus();
  });
}
async function selectPreviewBusinessDate(businessDate) {
  if (!businessDate) return false;
  const restoreDaySelector = () => {
    updateGlobalNav({ activeBusinessDate: activeBusinessDate || "" });
  };
  if (!(await guardPreviewNavigation())) {
    restoreDaySelector();
    return false;
  }
  // 用户已通过离开守卫并明确切日：关闭旧业务日的待决提示，避免旧选择作用于新日。
  if (businessDate !== activeBusinessDate) invalidateTodayPriceDetailResolution();
  // 本次切日意图代次：守卫通过后即确立，便于识别已被更新选择取代的在途请求。
  const epoch = stationSwitchEpoch;
  const dayEpoch = beginDayRequestEpoch();
  const attemptStale = () => epoch !== stationSwitchEpoch || dayEpoch !== dayRequestEpoch;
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
      if (activeBusinessDate) await loadDashboardDay(activeBusinessDate);
      else renderDashboardPayload(null);
    } catch (ignored) {
      // 恢复也失败：不再追加提示，避免连续弹错。
    }
    toastError("业务日切换失败：", error);
    return false;
  }
}
async function showView(view, updateUrl) {
  var targetView = validViews.has(view) ? view : "today";
  var currentView = document.querySelector(".view-panel.active")?.dataset.view;
  if (!(await guardPreviewNavigation(currentView || "global"))) return false;
  if (targetView === "today" && currentView !== "today" && activeBusinessDate) {
    try { await loadDashboardDay(activeBusinessDate); }
    catch (error) { toastError("今日工作刷新失败：", error); }
  }
  document.querySelectorAll(".view-panel").forEach(function toggle(panel) {
    panel.classList.toggle("active", panel.dataset.view === targetView);
  });
  updateGlobalNav({ activeView: targetView });
  document.querySelector(".app-shell")?.classList.toggle("report-preview-mode", targetView === "report-preview");
  if (updateUrl !== false) history.replaceState(null, "", "#" + targetView);
  if (targetView === "history" && typeof loadBusinessDayHistory === "function") loadBusinessDayHistory();
  if (targetView === "settings") loadStationSettings();
  // 两个分析页分别按需加载，避免今日工作链路请求分析接口。
  if (targetView === "analytics") loadAnalyticsDashboard();
  if (targetView === "customer-analysis") loadCustomerAnalysisView();
  if (targetView === "report-preview") {
    window.dispatchEvent(new CustomEvent("petrol:report-preview-activate", {
      detail: { businessDate: activeBusinessDate },
    }));
  }
}

window.PetrolAppBridge = {
  getBusinessDate: () => activeBusinessDate,
  // 初始化完成前不从静态 DOM 猜站点；省略请求头后由服务端当前配置安全读取。
  getStationName: () => stationSettings?.active_station || "",
  openNav: openGlobalNav,
  registerDraftGuard,
  requestTodayPriceDetailResolution,
  beginTodayWorkflowAction,
  askUnsaved: askUnsavedPreview,
  selectBusinessDate: selectPreviewBusinessDate,
  showView,
  openTodayPriceDetail: async () => {
    var currentView = document.querySelector(".view-panel.active")?.dataset.view;
    if (currentView !== "today" && (await showView("today")) === false) return false;
    var businessDate = activeBusinessDate || el("business-day-select")?.value || "";
    if (!businessDate) return false;
    var shiftDetail = el("workflow-shift-detail");
    if (shiftDetail) shiftDetail.hidden = false;
    window.dispatchEvent(new CustomEvent("petrol:today-handover-activate", {
      detail: { businessDate, section: "price" },
    }));
    return true;
  },
  closeTodayHandover: async () => {
    if (!(await guardPreviewNavigation())) return false;
    if (activeBusinessDate) {
      try { await loadDashboardDay(activeBusinessDate); }
      catch (error) { toastError("今日工作刷新失败：", error); return false; }
    }
    var shiftDetail = el("workflow-shift-detail");
    if (shiftDetail) shiftDetail.hidden = true;
    requestAnimationFrame(() => el("workflow-current-task")?.scrollIntoView({ block: "start", behavior: "smooth" }));
    return true;
  },
};
window.dispatchEvent(new CustomEvent("petrol:app-bridge-ready"));

// 数据中心枢纽卡数量徽标：进入时拉取渲染，拉取失败则不显示数字、不报错。
function updateHubBadge(key, count) {
  const badge = document.querySelector(`[data-hub-count="${key}"]`);
  if (!badge) return;
  if (count == null || !Number.isFinite(count)) {
    badge.hidden = true;
    return;
  }
  badge.textContent = count > 99 ? "99+" : String(count);
  badge.hidden = false;
}

function reportHistoryRows(payload) {
  return Array.isArray(payload?.reports) ? payload.reports : [];
}

function operationLogRows(payload) {
  return Array.isArray(payload?.operations) ? payload.operations : [];
}

async function refreshHubBadges() {
  if (!document.querySelector("[data-hub-count]")) return;
  try {
    const history = await fetchJson("/api/reports/history", { timeout: QUICK_PROBE_TIMEOUT_MS });
    updateHubBadge("report-management", reportHistoryRows(history).length);
  } catch {
    // 徽标拉取失败保持隐藏
  }
  try {
    const imports = await fetchJson("/api/imports", { timeout: QUICK_PROBE_TIMEOUT_MS });
    updateHubBadge("imports", (imports.batches || []).length);
  } catch {
    // 徽标拉取失败保持隐藏
  }
  updateHubBadge("alerts", latestSummary?.warnings?.length ?? null);
}

function setMessage(type, text) {
  const target = el("upload-result");
  if (!target) return;
  target.className = `dashboard-status-text ${type || ""}`;
  target.textContent = text;
}

function operationLogNode(title, detail) {
  const row = document.createElement("div");
  const heading = document.createElement("strong");
  const body = document.createElement("span");
  heading.textContent = String(title || "操作");
  body.textContent = String(detail || "");
  row.append(heading, body);
  return row;
}

function logOperation(title, detail) {
  const target = el("operation-log");
  if (!target) return;
  if (typeof window !== "undefined" && window.PetrolOperationLog) {
    window.PetrolOperationLog.prepend({ title: String(title || "操作"), detail: String(detail || "") });
    return;
  }
  if (target.classList.contains("empty-state")) {
    target.className = "simple-table";
    target.textContent = "";
  }
  target.prepend(operationLogNode(title, detail));
}

function updateClock() {
  const target = el("system-time");
  if (target) target.textContent = new Date().toLocaleString("zh-CN", { hour12: false });
}

// 统一 API 访问层（frontend/api.js → /api.js）：站点头、超时/取消、
// 错误详情与下载都收口到 PetrolStationAPI，这里保持原函数名与契约。
async function fetchJson(url, options) {
  return PetrolStationAPI.request(url, options);
}

// 有界快速探测的显式超时（健康检查、徽标）：这些接口工作量小、失败只影响提示，
// 卡住时按失败处理而不是让界面长时间悬置。正式出报、完整备份等大工作量
// 操作刻意不设超时——目标机性能门槛（DEC-05）未签认前，不能用臆测时限中止合法长操作。
const QUICK_PROBE_TIMEOUT_MS = 15000;

async function checkHealth() {
  try {
    await fetchJson("/api/health", { timeout: QUICK_PROBE_TIMEOUT_MS });
    updateGlobalNav({ healthText: "本地数据 · 正常" });
  } catch {
    updateGlobalNav({ healthText: "本地数据 · 未连接" });
  }
}

function smartImportIsOpen() {
  const dialog = el("smart-import-dialog");
  return Boolean(smartImportHasPreview() && dialog && !dialog.hidden);
}

function smartImportFocusableElements() {
  const dialog = el("smart-import-dialog");
  if (!dialog) return [];
  return Array.from(dialog.querySelectorAll("button, input, select, textarea, [href]"))
    .filter((node) => !node.disabled && !node.hidden && !node.closest("[hidden]"));
}

function trapSmartImportFocus(event) {
  if (event.key !== "Tab" || !smartImportIsOpen()) return;
  const elements = smartImportFocusableElements();
  const dialog = el("smart-import-dialog");
  if (!elements.length) {
    event.preventDefault();
    if (dialog) dialog.focus();
    return;
  }
  const first = elements[0];
  const last = elements[elements.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function setSmartImportCommittingState(committing) {
  const dialog = el("smart-import-dialog");
  const confirm = el("smart-import-confirm");
  const cancel = el("smart-import-cancel");
  const close = el("smart-import-close");
  if (dialog) dialog.setAttribute("aria-busy", committing ? "true" : "false");
  [confirm, cancel, close].forEach((button) => {
    if (button) button.disabled = committing;
  });
  if (!committing) {
    if (cancel) cancel.disabled = false;
    if (close) close.disabled = false;
    if (confirm) confirm.disabled = !smartImportHasPreview();
    if (smartImportHasPreview()) updateSmartImportConfirmState();
  } else if (dialog) {
    dialog.focus();
  }
}

function openSmartImportPicker(trigger, mode) {
  const owner = smartImportOwner();
  if (!owner || typeof owner.preparePicker !== "function" || !owner.preparePicker(trigger, mode)) return;
  const picker = el(owner.getMode() === "shift_report" ? "smart-import-shift-files" : "smart-import-order-files");
  if (picker) picker.click();
}

function setSmartImportDialogOpen(open) {
  const dialog = el("smart-import-dialog");
  const backdrop = el("smart-import-backdrop");
  if (!dialog || !backdrop) return;
  dialog.hidden = !open;
  backdrop.hidden = !open;
  if (open) {
    const close = el("smart-import-close");
    const focusTarget = close || smartImportFocusableElements()[0] || dialog;
    focusTarget.focus();
  }
}

async function cancelSmartImportPreview() {
  const owner = smartImportOwner();
  if (!owner || owner.isCommitting()) return false;
  const discarded = owner.discard();
  if (!discarded) {
    const status = el("smart-import-status");
    if (status) status.textContent = "正在保存导入数据，请稍候…";
    return false;
  }
  setSmartImportDialogOpen(false);
  if (discarded.previewId) {
    try {
      await PetrolStationAPI.request(`/api/smart-import/previews/${encodeURIComponent(discarded.previewId)}`, { method: "DELETE", keepalive: true });
    } catch {
      // 取消清理由服务端的两小时回收兜底；不能阻止用户关闭对话框。
    }
  }
  if (discarded.lastTrigger && typeof discarded.lastTrigger.focus === "function") discarded.lastTrigger.focus();
  return true;
}

function selectedSmartImportRows() {
  const owner = smartImportOwner();
  return owner && typeof owner.getSelectedItems === "function" ? owner.getSelectedItems() : [];
}

function smartImportSelectionMismatchReason() {
  const rows = selectedSmartImportRows();
  const expectedMismatch = rows.find((row) => row.businessDateMismatch);
  if (expectedMismatch) {
    const expected = expectedMismatch.expectedDate || "当前业务日";
    const actual = expectedMismatch.dates || "班报实际业务日";
    return `当前业务日为 ${expected}；所选班报属于 ${actual}，确认后将导入班报实际业务日。`;
  }
  const kinds = rows.map((row) => row.kind);
  if (!kinds.includes("order") || !kinds.includes("shift_report")) return "";
  const dates = [];
  rows.forEach((row) => {
    (row.dates || "").split(",").forEach((date) => {
      if (date) dates.push(date);
    });
  });
  return new Set(dates).size > 1 ? "订单明细与综合班报的业务日不一致，确认后将按各自业务日导入。" : "";
}

function updateSmartImportConfirmState() {
  const confirm = el("smart-import-confirm");
  const mismatch = el("smart-import-mismatch-row");
  const acknowledgement = el("smart-import-mismatch");
  const validation = el("smart-import-validation");
  if (!confirm || !mismatch || !acknowledgement) return;
  const hasSelection = selectedSmartImportRows().length > 0;
  const missingOrderDate = selectedSmartImportRows().some((row) => row.needsBusinessDate && !row.orderBusinessDate);
  const missingRowExclusionConfirmation = selectedSmartImportRows().some((row) => row.requiresRowExclusion && !row.excludeInvalidRowsConfirmed);
  const replacementReason = el("smart-import-replacement-reason");
  const replacementImpact = el("smart-import-replacement-impact");
  const replacementIncomplete = Boolean(
    replacementReason && replacementImpact
    && (!replacementReason.value.trim() || !replacementImpact.checked)
  );
  const mismatchReason = smartImportSelectionMismatchReason();
  const requiresAcknowledgement = Boolean(mismatchReason);
  mismatch.hidden = !requiresAcknowledgement;
  const mismatchCopy = mismatch.querySelector("span");
  if (mismatchCopy && mismatchReason) mismatchCopy.textContent = `我已确认：${mismatchReason}`;
  if (!requiresAcknowledgement) acknowledgement.checked = false;
  if (validation) validation.hidden = true;
  if (validation && missingOrderDate) {
    validation.textContent = "请选择整张订单表归属的业务日。";
    validation.hidden = false;
  }
  if (validation && missingRowExclusionConfirmation) {
    validation.textContent = "请确认排除已列出的异常订单行。";
    validation.hidden = false;
  }
  confirm.disabled = !hasSelection || missingOrderDate || missingRowExclusionConfirmation || replacementIncomplete
    || (requiresAcknowledgement && !acknowledgement.checked);
}

function duplicateSmartImportRecoveryDates(payload, mode) {
  const files = Array.isArray(payload && payload.files) ? payload.files : [];
  if (!files.length || !files.every((item) => item && item.kind === "duplicate")) return [];
  const expectedKind = mode === "shift_report" ? "shift_report" : "order";
  if (!files.every((item) => (item.original_kind || item.report_type) === expectedKind)) return [];
  const dates = files.reduce((allDates, item) => allDates.concat(item.business_dates || []), []);
  return [...new Set(dates)].sort();
}

function clearSmartImportResults() {
  window.PetrolSmartImportResults.clear();
}

function renderSmartImportPreview(payload) {
  const status = el("smart-import-status");
  clearSmartImportResults();
  const mode = smartImportCurrentMode();
  status.textContent = `已识别 ${payload.files.length} 个文件，请确认后导入。系统先按当前业务日边界 ${payload.boundary || "08:00"} 生成候选日期，再将整张订单表归入订单数最多的业务日；不使用文件名。`;
  const kindNames = { order: "订单明细", shift_report: "综合班报", duplicate: "重复文件", unknown: "无法识别" };
  const previewItems = (payload.files || []).map((item) => {
    const effectiveKind = item.kind === "duplicate" ? item.original_kind : item.kind;
    const isCurrentMode = effectiveKind === mode;
    const wrongEntry = !isCurrentMode && (effectiveKind === "order" || effectiveKind === "shift_report");
    return {
      id: item.id, kind: item.kind || "unknown", originalKind: item.original_kind || item.kind || "unknown",
      dates: (item.business_dates || []).join(","), expectedDate: item.expected_business_date || "",
      businessDateMismatch: Boolean(item.business_date_mismatch), filename: item.filename || "未命名文件",
      kindLabel: kindNames[item.kind] || "不支持的文件", dateLabel: (item.business_dates || []).join("、") || "未识别业务日",
      messages: item.messages || [], status: item.status || "", hiddenReference: item.kind === "reference",
      checked: Boolean(isCurrentMode && (item.status === "ready" || (item.kind === "order" && (item.status === "needs_business_date" || item.status === "needs_row_exclusion")))),
      disabled: item.status === "skipped" || !isCurrentMode, requiresRowExclusion: Boolean(isCurrentMode && item.kind === "order" && item.requires_row_exclusion),
      invalidRows: (item.invalid_rows || []).map((issue, index) => ({ key: `${issue.sheet}-${issue.excel_row}-${index}`, text: `${issue.sheet} 第 ${issue.excel_row} 行：${(issue.errors || []).join("；")}` })),
      needsBusinessDate: Boolean(isCurrentMode && item.kind === "order" && item.status === "needs_business_date"),
      dateOptions: (item.business_dates || []).map((date) => ({ value: date, label: !item.business_date_counts || item.business_date_counts[date] == null ? date : `${date}（${item.business_date_counts[date]} 条候选记录）` })),
      needsAttention: Boolean(isCurrentMode && item.kind === "order" && (item.requires_row_exclusion || item.status === "needs_business_date")),
      wrongEntryMessage: wrongEntry ? (effectiveKind === "order" ? "该文件是订单明细，请使用“上传订单明细”入口。" : "该文件是综合班报，请使用“上传综合班报”入口。") : "",
      initialState: item.status === "skipped" || !isCurrentMode ? "将跳过" : (item.requires_row_exclusion ? "待确认排除" : "待导入"),
    };
  });
  window.PetrolSmartImportPreviewList.render(previewItems);
  updateSmartImportConfirmState();
}

async function previewSmartImportFiles(files, mode) {
  const list = Array.from(files || []);
  if (!list.length) return;
  const owner = smartImportOwner();
  if (!owner || owner.isCommitting()) return;
  if (owner.hasPreview()) await cancelSmartImportPreview();
  const form = new FormData();
  list.forEach((file) => form.append("files", file));
  // 站点以已保存的配置为准（与请求头 X-Station 同源）；站点下拉在切换获批前只是暂选值，
  // 不能据此写入导入表单，否则守卫未批准时导入会指向未获批的新站点。
  const station = stationSettings && stationSettings.active_station ? stationSettings.active_station : "";
  const session = owner.startPreview(station, mode);
  if (session === null) return;
  if (station) form.append("station", station);
  if (owner.getMode() === "shift_report" && activeBusinessDate) form.append("expected_business_date", activeBusinessDate);
  setMessage("loading", "正在上传并识别所选 Excel 文件...");
  const status = el("smart-import-status");
  if (status) status.textContent = `正在上传并识别 ${list.length} 个文件，请稍候…`;
  window.PetrolSmartImportPreviewList.clear();
  setSmartImportDialogOpen(true);
  const payload = await fetchJson("/api/smart-import/preview", { method: "POST", body: form });
  // 上传期间切站或重新选文件：旧响应只由旧会话丢弃，不能打开新站点的预览。
  if (!owner.completePreview(payload, station, session)) return;
  const duplicateDates = duplicateSmartImportRecoveryDates(payload, owner.getMode());
  if (duplicateDates.length) {
    const date = duplicateDates[duplicateDates.length - 1];
    const label = owner.getMode() === "shift_report" ? "综合班报" : "订单明细";
    const message = `${label}均已导入，本次已跳过 ${payload.files.length} 个重复文件；已有业务日：${duplicateDates.join("、")}。`;
    setMessage("info", message);
    showToast("info", message);
    await cancelSmartImportPreview();
    viewedWorkflowStep = null;
    const refreshed = await refreshSmartImportAfterCommit(duplicateDates);
    if (!refreshed) setMessage("warning", "重复文件已跳过，但页面刷新失败，请手动刷新。");
    return;
  }
  renderSmartImportPreview(payload);
  setSmartImportDialogOpen(true);
}

function smartImportSelections() {
  const owner = smartImportOwner();
  return owner && typeof owner.getSelections === "function" ? owner.getSelections() : [];
}

function updateSmartImportPreviewResults(payload) {
  window.PetrolSmartImportPreviewList.applyResults(payload.files || []);
}

function renderSmartImportResults(payload) {
  const conflictItems = (payload.files || []).filter((item) => item.status === "conflict");
  const impact = conflictItems.length ? (conflictItems[0].impact || {}) : {};
  const replacementBlocked = conflictItems.some((item) => item.impact && item.impact.replacement_allowed === false);
  const resultModel = {
    items: (payload.files || []).map((item, index) => {
      const message = (item.messages || []).join("；");
      const statusText = item.status === "imported" ? "已导入" : (item.status === "conflict" ? "发现订单冲突，尚未替换" : "已跳过");
      return { key: `${item.id || item.filename || "file"}-${index}`, className: item.status === "imported" ? "smart-import-result-success" : "smart-import-result-skip", text: `${item.filename || "文件"}：${statusText}${message ? `（${message}）` : ""}` };
    }),
    conflict: conflictItems.length ? {
      title: replacementBlocked ? "源文件内部订单冲突" : "受控替换确认",
      summary: replacementBlocked ? "同一源文件内存在相同订单号但内容不同的记录，不能通过受控替换选择其中一条；请修正源文件后重新上传。" : `将替换 ${impact.replacement_orders || conflictItems.reduce((count, item) => count + (item.conflicts || []).length, 0)} 条订单；影响业务日：${(impact.business_dates || []).join("、") || "见上方冲突"}；将使 ${impact.report_batches_to_invalidate || 0} 个现有报表批次失效并需重新生成。`,
      blocked: replacementBlocked,
      count: conflictItems.reduce((count, item) => count + (item.conflicts || []).length, 0),
      entries: conflictItems.reduce((entries, file) => entries.concat((file.conflicts || []).map((conflict, index) => ({
        key: `${file.id || file.filename || "file"}-${index}`,
        title: `${conflict.business_date || "未知业务日"} · ${conflict.order_type || "订单"} · 订单号 ${conflict.order_no || "（空）"}`,
        differences: (conflict.differences || []).map((difference) => `${difference.field || "字段"}：已保存 ${difference.existing == null || difference.existing === "" ? "（空）" : String(difference.existing)} → 本次 ${difference.incoming == null || difference.incoming === "" ? "（空）" : String(difference.incoming)}`),
      }))), []),
    } : null,
    waitingText: payload.waiting_for_order ? `班报已保存，等待同日订单后自动对账：${(payload.waiting_for_order_dates || []).join("、")}。` : "",
  };
  window.PetrolSmartImportResults.render(resultModel);
  const reason = el("smart-import-replacement-reason");
  const confirmation = el("smart-import-replacement-impact");
  if (reason) reason.addEventListener("input", updateSmartImportConfirmState);
  if (confirmation) confirmation.addEventListener("change", updateSmartImportConfirmState);
  if (resultModel.conflict) {
    const commit = el("smart-import-confirm");
    if (commit) commit.textContent = "确认受控替换";
  }
  updateSmartImportConfirmState();
}

function closeSmartImportAfterSuccessfulImport() {
  window.setTimeout(function closeAfterSuccess() {
    if (smartImportIsCommitted()) {
      showView("today");
      setSmartImportDialogOpen(false);
      var primary = document.querySelector(
        "#workflow-current-task button.primary-button, "
        + "#workflow-current-task button.secondary-button",
      );
      if (primary) primary.focus();
    }
  }, 250);
}

async function refreshSmartImportAfterCommit(successfulDates) {
  try {
    if (successfulDates.length) {
      await loadDashboardDays();
      activeBusinessDate = successfulDates[successfulDates.length - 1];
      await loadDashboardDay(activeBusinessDate);
    }
    await refreshHubBadges();
    return true;
  } catch {
    return false;
  }
}

async function commitSmartImportPreview() {
  const owner = smartImportOwner();
  const commit = owner && typeof owner.startCommit === "function" ? owner.startCommit(activeStationName()) : null;
  if (!commit) return;
  let smartImportCommittedSuccessfully = false;
  setSmartImportCommittingState(true);
  const button = el("smart-import-confirm");
  try {
    const payload = await withButtonLoading(button, () => fetchJson("/api/smart-import/commit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preview_id: commit.preview.preview_id,
        selections: smartImportSelections(),
        confirm_date_mismatch: Boolean(el("smart-import-mismatch") && el("smart-import-mismatch").checked),
        confirm_expected_date_mismatch: Boolean(el("smart-import-mismatch") && el("smart-import-mismatch").checked),
        replace_order_conflicts: Boolean(el("smart-import-replacement-reason")),
        confirm_replacement_impact: Boolean(el("smart-import-replacement-impact") && el("smart-import-replacement-impact").checked),
        replacement_reason: el("smart-import-replacement-reason") ? el("smart-import-replacement-reason").value.trim() : "",
      }),
    }));
    // 提交期间不会允许切站；仍复核会话以防其他入口替换了预览上下文。
    if (!owner.isCurrent(commit.station, commit.token)) return;
    updateSmartImportPreviewResults(payload);
    renderSmartImportResults(payload);
    owner.markCommitted(payload.replacement_required);
    viewedWorkflowStep = null;
    const orderDates = payload.order_business_dates || [];
    smartImportCommittedSuccessfully = Number(payload.imported_count || 0) > 0;
    if (payload.replacement_required) smartImportCommittedSuccessfully = false;
    const refreshed = await refreshSmartImportAfterCommit(payload.business_dates || orderDates);
    const completedMessage = payload.replacement_required
      ? "发现同号不同内容订单，尚未覆盖；请核对影响、填写原因后再次确认。"
      : (payload.waiting_for_order ? "班报已保存，等待同日订单后自动对账。" : `已导入 ${payload.imported_count || 0} 个文件，跳过 ${payload.skipped_count || 0} 个文件。`);
    const message = refreshed ? completedMessage : "数据已导入，页面刷新失败，请手动刷新。";
    const messageType = refreshed && payload.imported_count && !payload.replacement_required ? "success" : "warning";
    setMessage(messageType, message);
    showToast(messageType, message);
    logOperation("智能导入", message);
    if (payload.replacement_required) updateSmartImportConfirmState();
  } finally {
    owner.finishCommit(commit.token);
    setSmartImportCommittingState(false);
    if (smartImportCommittedSuccessfully && owner.isCurrent(commit.station, commit.token)) closeSmartImportAfterSuccessfulImport();
  }
}

// 保留旧函数名供既有页面调用，但分别进入订单或班报入口。
async function uploadOrderFile(file) { return previewSmartImportFiles(file ? [file] : [], "order"); }
async function uploadShiftReportFiles(files) { return previewSmartImportFiles(files, "shift_report"); }

async function loadDashboardDays() {
  const epoch = stationSwitchEpoch;
  const dayEpoch = beginDayRequestEpoch();
  let payload;
  try {
    payload = await fetchJson("/api/business-days");
    // 切站或更新的业务日请求已发出：旧响应作废，不覆盖当前界面（返回 null 由调用方静默放弃）。
    if (epoch !== stationSwitchEpoch || dayEpoch !== dayRequestEpoch) return null;
  } catch (error) {
    // 过期请求的失败同样静默退出，不得清空/污染当前界面或误报刷新失败。
    if (epoch !== stationSwitchEpoch || dayEpoch !== dayRequestEpoch) return null;
    throw error;
  }
  const days = payload.days || [];
  // 重建选项后让下拉显示与当前数据保持一致，否则浏览器默认选中第一项，
  // 会出现“下拉显示 A 日、页面数据还是 B 日”的脱节。
  const stillExists = days.some((item) => item.business_date === activeBusinessDate);
  const nextActive = stillExists ? activeBusinessDate : (days[0]?.business_date ?? "");
  updateGlobalNav({ businessDays: days.map((item) => item.business_date), activeBusinessDate: nextActive });
  return days;
}

async function loadCurrentDashboard() {
  const epoch = stationSwitchEpoch;
  try {
    const days = await loadDashboardDays();
    if (days === null) return null; // 切站在途：旧响应已作废，由新一次的加载接管界面
    const navState = globalNavState();
    const current = navState ? navState.activeBusinessDate : el("business-day-select")?.value;
    if (days.length) return await loadDashboardDay(current || days[0].business_date);
    if (activeBusinessDate && window.PetrolSupplementEditor?.guardNavigation
        && !(await window.PetrolSupplementEditor.guardNavigation())) return false;
    renderDashboardPayload(null);
    return true;
  } catch {
    // loadDashboardDays/loadDashboardDay 内部已把过期失败降级为静默；
    // 能走到这里的只有“仍属当前站点”的新鲜失败，才允许清空并报告。
    if (epoch !== stationSwitchEpoch) return null;
    if (window.PetrolSupplementEditor?.guardNavigation
        && !(await window.PetrolSupplementEditor.guardNavigation())) return false;
    renderDashboardPayload(null);
    return false;
  }
}

function setStationSwitchStatus(type, text) {
  updateGlobalNav({ switchStatusType: type || "", switchStatusText: text || "" });
}

function renderStationSwitcher(settings) {
  if (!settings) return;
  const stations = settings.stations || [];
  const active = settings.active_station || stations[0] || "";
  updateGlobalNav({ stations, activeStation: active, stationName: active });
}

async function switchActiveStation(name) {
  const intentEpoch = ++stationSwitchIntentEpoch;
  const previous = stationSettings && stationSettings.active_station ? stationSettings.active_station : "";
  const revertStationSelect = () => updateGlobalNav({ activeStation: previous });
  if (stationSettingsSaving) {
    revertStationSelect();
    setStationSwitchStatus("warning", "站点配置保存中，请等待完成后再切换站点。");
    showToast("warning", "站点配置保存中，请等待完成后再切换站点。");
    return;
  }
  // 提交中的导入不能切站：提交请求携带的是当前站点预览会话，必须先完成。
  if (typeof smartImportOwner === "function") {
    const importOwner = smartImportOwner();
    if (importOwner && importOwner.isCommitting && importOwner.isCommitting()) {
      revertStationSelect();
      setStationSwitchStatus("warning", "智能导入正在提交，请等待完成后再切换站点。");
      showToast("warning", "智能导入正在提交，请等待完成后再切换站点。");
      return;
    }
  }
  if (stationSettingsDirty) {
    revertStationSelect();
    setStationSwitchStatus("warning", "请先保存或放弃站点配置，再切换站点。");
    showToast("warning", "请先保存或放弃站点配置，再切换站点。");
    return;
  }
  if (!name || name === previous) {
    if (stationSwitchInFlight) {
      // 切换进行中又选回旧站点：同样归位到在途目标，避免显示停在旧站点。
      updateGlobalNav({ activeStation: stationSwitchTarget });
      setStationSwitchStatus("warning", "站点切换进行中，请稍候再切换。");
    }
    return;
  }
  const navigationAllowed = await guardPreviewNavigation();
  if (intentEpoch !== stationSwitchIntentEpoch) return;
  if (!navigationAllowed) { revertStationSelect(); return; }
  // 预览尚未落库，切站前以旧站点上下文取消它，避免其后续提交到新站点。
  if (typeof smartImportOwner === "function") {
    const importOwner = smartImportOwner();
    if (importOwner && importOwner.hasPreview && importOwner.hasPreview()) {
      await cancelSmartImportPreview();
      if (intentEpoch !== stationSwitchIntentEpoch) return;
    }
  }
  if (stationSwitchInFlight) {
    // 服务端切换请求已在途后拒绝第二个 PUT，并保持下拉与在途目标一致。
    updateGlobalNav({ activeStation: stationSwitchTarget });
    setStationSwitchStatus("warning", "站点切换进行中，请稍候再切换。");
    return;
  }
  // 切站已通过守卫且即将提交：旧站点的快报决定不再可用。
  invalidateTodayPriceDetailResolution();
  // 自增切站代次：此后到达的站点 A 在途响应一律作废，不能覆盖站点 B 的界面。
  stationSwitchInFlight = true;
  stationSwitchTarget = name;
  updateGlobalNav({ stationSwitcherDisabled: true });
  stationSwitchEpoch += 1;
  try {
    setStationSwitchStatus("loading", `正在切换到 ${name} ...`);
    let response;
    try {
      const payload = await fetchJson("/api/settings/station");
      const settings = { ...payload.settings, active_station: name };
      response = await fetchJson("/api/settings/station", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ settings }),
      });
    } catch (error) {
      // 只有切换请求本身失败才回退下拉：此时服务端仍是原站点。
      revertStationSelect();
      setStationSwitchStatus("error", `站点切换失败：${error.message}`);
      // 补录编辑器若因用户选择“放弃修改”刚清空，应重新加载原站点原日期，避免停在空白不可保存状态。
      if (window.PetrolSupplementEditor && window.PetrolSupplementEditor.refreshCurrent) window.PetrolSupplementEditor.refreshCurrent();
      return;
    }
    // 服务端已是新站点；此后的渲染或数据刷新失败都不再回退站点归属，只提示手动刷新。
    try {
      stationSettingsLoadEpoch += 1;
      renderStationSettings(response.settings);
      renderStationSwitcher(response.settings);
      setStationSwitchStatus("success", `已切换到站点 ${name}`);
    } catch (error) {
      updateGlobalNav({ activeStation: name, stationName: name });
      setStationSwitchStatus("warning", `已切换到站点 ${name}，但界面刷新失败，请手动刷新页面。`);
    }
    if (typeof resetStationScopedUi === "function") resetStationScopedUi(name);
    const stationListRefresh = loadStationList();
    const operationLogRefresh = loadOperationLogs();
    const results = [await loadCurrentDashboard()];
    const stationListReady = await stationListRefresh;
    await operationLogRefresh;
    // null 表示被更新的切换作废（连续切站）；仅统计仍属本次切换的结果。
    const settled = results.filter((result) => result !== null);
    if (!stationListReady) setStationSwitchStatus("warning", `已切换到站点 ${name}，但站点列表刷新失败，请手动刷新页面。`);
    if (settled.length && !settled.every(Boolean)) setStationSwitchStatus("warning", `已切换到站点 ${name}，但相关数据刷新失败，请手动刷新页面。`);
    // 只在新站点上下文准备完成后通知预览岛重新加载，避免将旧站点预览留在后台。
    if (results[0] !== null) {
      window.dispatchEvent(new CustomEvent("petrol:station-context-ready", {
        detail: { stationName: name, businessDate: activeBusinessDate || "" },
      }));
    }
    if (analyticsActiveView() === "analytics") loadAnalyticsDashboard();
    if (analyticsActiveView() === "customer-analysis") loadCustomerAnalysisView();
  } finally {
    stationSwitchInFlight = false;
    stationSwitchTarget = "";
    updateGlobalNav({ stationSwitcherDisabled: false });
  }
}

async function loadDashboardDay(value, dayEpochArg) {
  if (!value) return false;
  if (activeBusinessDate && value !== activeBusinessDate && window.PetrolSupplementEditor && window.PetrolSupplementEditor.guardNavigation
      && !(await window.PetrolSupplementEditor.guardNavigation())) {
    updateGlobalNav({ activeBusinessDate });
    return false;
  }
  const epoch = stationSwitchEpoch;
  // 新一次业务日加载：作废上一次业务在途的主请求与子请求（同站点快速切日场景）。
  // 调用方已自建代次时沿用之，避免同一意图被自身重复作废旧请求。
  const dayEpoch = dayEpochArg === undefined ? beginDayRequestEpoch() : dayEpochArg;
  const stale = () => epoch !== stationSwitchEpoch || dayEpoch !== dayRequestEpoch;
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
  renderDashboardPayload(payload);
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

function renderDashboardPayload(payload) {
  // 服务端刷新后丢弃临时步骤浏览位置，真实进度重新从响应派生。
  viewedWorkflowStep = null;
  if (!payload || !payload.business_date) {
    renderShiftReportPanel();
    renderTodayWorkspace(null);
    setMessage("muted", "暂无历史订单，请上传订单明细。");
    // 渲染成功后才提交状态：渲染抛错时旧业务日保持有效，调用方可完整回退。
    uploadId = null;
    activeBusinessDate = null;
    latestSummary = null;
    latestBusinessDayPayload = null;
    if (window.PetrolSupplementEditor && typeof window.PetrolSupplementEditor.setMainBusinessDate === "function") {
      window.PetrolSupplementEditor.setMainBusinessDate(null, true);
    }
    updateGlobalNav({ activeBusinessDate: "" });
    return;
  }
  const nextUploadId = payload.upload_id || null;
  latestBusinessDayPayload = payload;
  latestSummary = payload.summary;
  renderShiftReportPanel();
  renderTodayWorkspace(payload);
  // 渲染成功后才提交业务日：上述任一步抛错时 activeBusinessDate 仍是旧值，
  // selectPreviewBusinessDate 的 catch 才能正确恢复下拉与状态。
  uploadId = nextUploadId;
  // 仅主业务日真正变化时通知补录编辑器重置；同日刷新保留用户正在查看的补录日期。
  const dayChanged = payload.business_date !== activeBusinessDate;
  activeBusinessDate = payload.business_date;
  if (window.PetrolSupplementEditor && typeof window.PetrolSupplementEditor.setMainBusinessDate === "function") {
    window.PetrolSupplementEditor.setMainBusinessDate(payload.business_date, dayChanged);
  }
  updateGlobalNav({ activeBusinessDate: payload.business_date });
}

function formatNumber(value) {
  return money.format(Number(value || 0));
}

function renderWorkflowOrderContext(payload) {
  var context = el("workflow-context");
  if (!context) return;
  var sources = payload && payload.source_batches ? payload.source_batches : [];
  var orderSource = sources.find(function findOrder(item) {
    return item.kind !== "shift_report";
  });
  context.textContent = "";
  var title = document.createElement("h2");
  var filename = document.createElement("p");
  title.textContent = "已导入的订单文件";
  filename.textContent = orderSource ? orderSource.filename : "订单明细已导入";
  context.append(title, filename);
}

function todayWorkflowAction(id, label, className) {
  return { id: id, label: label, className: className || "primary-button" };
}

function workflowSourceFilename(payload, kind) {
  var source = (payload?.source_batches || []).find(function matchWorkflowSource(item) {
    return kind === "shift_report" ? item.kind === "shift_report" : item.kind !== "shift_report";
  });
  return source?.filename || (kind === "shift_report" ? "未找到班报来源文件记录" : "未找到订单来源文件记录");
}

function buildTodayWorkflowTask(step, payload, state) {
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

  if (orderOnly && step >= 2 && step <= 4) return {
    title: step === 2 ? "班报步骤已跳过" : (step === 3 ? "快报明细步骤已跳过" : "班报确认步骤已跳过"),
    description: "本业务日已选择仅使用订单数据出报。稍后仍可补传班报并重新核对。",
    status: "当前服务端流程：仅订单出报",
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

  if (step === 3 && completed) {
    var quickDetailMissing = (payload?.supplement_requirements || []).some(function missingPriceDetail(item) {
      return item.key === "price_detail" && item.status === "missing";
    });
    return {
      title: "快报明细步骤已处理",
      description: quickDetailMissing ? "快报明细仍待补录；这不会阻止普通页面导航，可稍后返回填写。" : "服务端记录的流程已越过快报明细步骤。",
      status: quickDetailMissing ? "快报明细待补录" : "第 3 步已完成",
      recap: [["快报明细", quickDetailMissing ? "尚未填写" : "已保存"]]
        .map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
      actions: [todayWorkflowAction("workflow-continue-next-step", "继续下一步"), ...(quickDetailMissing ? [todayWorkflowAction("workflow-open-today-price-detail", "返回填写快报明细", "secondary-button")] : [])],
    };
  }

  if (step === 4 && completed) return {
    title: "班报核对已确认",
    description: "确认状态来自服务端；可以继续查看报表生成步骤。",
    status: "第 4 步已完成",
    recap: [["班报状态", "已确认"], ["业务日", payload?.business_date || "—"]]
      .map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
    actions: [todayWorkflowAction("workflow-continue-next-step", "继续下一步")],
  };

  if (step === 5 && state?.complete) {
    var files = payload?.latest_report?.files || {};
    var reportRows = Object.keys(files).map(function reportRecap(type) {
      return { label: type, value: files[type]?.filename || "已生成" };
    });
    return {
      title: "今日报表已生成",
      description: "生成状态和文件清单均来自服务端，可打开预览查看或重新生成。",
      status: "第 5 步已完成",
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
      : "有班报时可继续核对；当天没有班报，也可明确使用订单数据出报。",
    actions: hasShiftReport
      ? [todayWorkflowAction("workflow-show-full-shift", "查看油交接班数据", "secondary-button")]
      : [todayWorkflowAction("workflow-shift-upload", "选择综合班报"), todayWorkflowAction("workflow-skip-shift-report", "暂不上传，使用订单数据继续", "secondary-button")],
  };
  if (step === 3) {
    var shiftCheck = (payload?.reconciliation || []).find(function findShift(row) { return row.key === "shift_net_volume"; });
    var issue = shiftCheck && shiftCheck.status === "difference";
    var reviewText = shiftCheck && shiftCheck.system_value != null
      ? "订单口径 " + formatNumber(shiftCheck.system_value) + " 升；班报口径 " + formatNumber(shiftCheck.reference_value) + " 升；差异 " + formatNumber(shiftCheck.difference) + " 升。"
      : "系统已完成订单与班报核对。";
    return {
      title: "填写快报单价明细",
      description: "根据当天油交接班记录逐条填写油品、单价档和销量；订单数据会自动带入车流量，累计吨数由历史订单统一计算。",
      actions: [todayWorkflowAction("workflow-open-today-price-detail", "填写快报单价明细")],
      review: {
        kind: issue ? "warning" : "success",
        title: issue ? "发现 1 项需要确认" : "核对通过",
        text: reviewText,
        button: todayWorkflowAction("workflow-show-full-shift", "核对完整油交接班表", "secondary-button"),
      },
      afterActions: [todayWorkflowAction(issue ? "workflow-acknowledge-difference" : "workflow-review-complete", issue ? "我已核对差异，继续确认" : "继续确认结果", "secondary-button")],
    };
  }
  if (step === 4) {
    var summary = payload?.summary || {};
    var report = payload?.shift_report || {};
    var comparison = report.comparison || {};
    return {
      title: "确认班报与订单核对结果",
      description: "确认前仍可重新打开油交接班表修改；确认后即可进入最终报表预览。",
      recap: [["订单业务日", payload?.business_date || "—"], ["班报业务日", report.business_date || payload?.business_date || "—"], ["订单口径总销量", formatNumber(summary.total_volume_liters) + " 升"], ["班报口径总销量", formatNumber(comparison.meter_gross_volume) + " 升"]].map(function toRecap(row) { return { label: row[0], value: row[1] }; }),
      actions: [todayWorkflowAction("workflow-show-full-shift", "重新打开油交接班表", "secondary-button"), todayWorkflowAction("workflow-confirm-result", "确认班报核对结果")],
    };
  }
  var missingRequirements = (payload?.supplement_requirements || []).filter(function filterMissing(item) { return item.status === "missing"; });
  var quickDetailMissing = missingRequirements.some(function isQuickDetail(item) { return item.key === "price_detail"; });
  var actions = [];
  if (quickDetailMissing) actions.push(todayWorkflowAction("workflow-open-today-price-detail", "先填写快报单价明细", "secondary-button"));
  if (missingRequirements.length && !quickDetailMissing) actions.push(todayWorkflowAction("workflow-open-supplements", "去报表预览补录", "secondary-button"));
  if (orderOnly) actions.push(todayWorkflowAction("workflow-upload-shift-report", "补传班报", "secondary-button"));
  actions.push(todayWorkflowAction("workflow-open-report-preview", "预览并生成报表"));
  return {
    title: orderOnly ? "生成仅订单数据报表" : "生成今天的经营报表",
    description: orderOnly
      ? "本次报表仅基于订单数据；以后补传班报后，需要重新核对并生成报表。"
      : (missingRequirements.length ? `仍有 ${missingRequirements.length} 项补充信息未完成；可先补齐后再出报，或先生成并保留待录入提醒。` : "补充信息已完整，系统将生成销售日报、支付汇总和班报核对表。"),
    actions: actions,
  };
}

function renderCurrentWorkflowTask(step, payload) {
  var taskModel = buildTodayWorkflowTask(step, payload, PetrolWorkflow.derive(payload));
  if (step > 1 && payload?.shift_report_mode !== "skipped") {
    taskModel.backAction = todayWorkflowAction("workflow-return-previous-step", "返回上一步", "secondary-button workflow-back-button");
  }
  window.PetrolTodayWorkflowTask.render(taskModel);
  if (step === 2) renderWorkflowOrderContext(payload);
}

function returnToPreviousWorkflowStep() {
  var derived = PetrolWorkflow.derive(latestBusinessDayPayload);
  var currentStep = viewedWorkflowStep ?? derived.currentStep;
  if (currentStep <= 1) return;
  viewedWorkflowStep = currentStep - 1;
  var shiftDetail = el("workflow-shift-detail");
  if (shiftDetail) shiftDetail.hidden = true;
  renderTodayWorkspace(latestBusinessDayPayload);
  requestAnimationFrame(() => el("workflow-current-task")?.scrollIntoView({ block: "start", behavior: "smooth" }));
}

function renderWorkflowProgress(state, viewedStep) {
  const labels = ["上传订单", "上传班报", "填写快报明细", "确认班报", "生成报表"];
  const items = labels.map(function createWorkflowProgressItem(label, index) {
    var stepNumber = index + 1;
    var skipped = Boolean(state.orderOnly) && stepNumber >= 2 && stepNumber <= 4;
    var complete = !skipped && (stepNumber < state.currentStep || state.complete);
    var current = stepNumber === state.currentStep && !state.complete;
    return {
      step: stepNumber,
      label: label,
      skipped: skipped,
      complete: complete,
      current: current,
      viewing: stepNumber === viewedStep,
      status: skipped ? "已跳过" : (complete ? "已完成" : (current ? "当前步骤" : "等待")),
    };
  });
  window.PetrolTodayWorkflowProgress.render(items);
}

function updateTodayNavigationStatus(state) {
  var completion = el("today-completion-status");
  var text = state.complete ? "今日已完成" : "进行到第 " + state.currentStep + " 步";
  updateGlobalNav({ todayStatus: text });
  if (completion) completion.textContent = text;
}

function renderCompletedReportBand(report) {
  var names = {
    sales_daily: "销售日报",
    payment_detail: "支付汇总",
    shift_handover: "班报核对表",
  };
  if (window.PetrolCompletedReportList) window.PetrolCompletedReportList.render(Object.keys(report.files || {}).map(function completedReportModel(type) {
    return { type: type, label: names[type] || type, filename: report.files[type].filename };
  }));
}

function renderCompletedDashboard(payload) {
  var orderOnly = payload && payload.shift_report_mode === "skipped";
  if (window.PetrolCompletedSummary) window.PetrolCompletedSummary.render({
    date: payload.business_date || "",
    completion: orderOnly ? "订单版报表已生成" : "报表已生成",
    confirmation: orderOnly ? "班报未上传 · 可随时补传" : "班报核对已确认",
    orderOnly: orderOnly,
  });
  renderCompletedReportBand(payload.latest_report || { files: {} });
}

function renderTodayDashboardEntry(payload, visible) {
  var panel = el("today-dashboard-entry");
  if (!panel) return;
  panel.hidden = !visible || !(payload && payload.summary);
}

async function triggerDownload(url, filename) {
  // 普通 <a href> 无法携带 X-Station；统一模块先带站点头取回 Blob，
  // 再下载本地 object URL，确保历史与当日报表不串站。
  return PetrolStationAPI.download(url, { filename: filename });
}

function todaySupplementMissingCount(payload) {
  return (payload?.supplement_requirements || []).filter((item) => item.status === "missing").length;
}

function renderTodayWorkspace(payload) {
  latestBusinessDayPayload = payload || null;
  var state = PetrolWorkflow.derive(payload);
  var workflowStep = viewedWorkflowStep === null ? state.currentStep : viewedWorkflowStep;
  var workflowVisible = state.mode !== "dashboard" || viewedWorkflowStep !== null;
  var dateLabel = el("today-business-date");
  if (dateLabel) dateLabel.textContent = payload && payload.business_date
    ? "业务日 " + payload.business_date
    : "当前业务日";
  renderWorkflowProgress(state, viewedWorkflowStep);
  updateTodayNavigationStatus(state);
  el("today-header").hidden = !workflowVisible;
  el("workflow-steps").hidden = !workflowVisible;
  el("workflow-current-task").hidden = !workflowVisible;
  // 文件摘要只属于“上传班报”步骤；进入核对、确认或出报后不保留空白/陈旧摘要条。
  el("workflow-context").hidden = !workflowVisible || workflowStep !== 2;
  el("completed-dashboard").hidden = workflowVisible;
  renderTodayDashboardEntry(payload, workflowVisible);
  if (!workflowVisible) {
    renderCompletedDashboard(payload);
    return;
  }
  renderCurrentWorkflowTask(workflowStep, payload);
}

async function advanceWorkflowView(triggerButton) {
  const releaseAction = beginTodayWorkflowAction(triggerButton);
  if (!releaseAction) return;
  const actionScope = currentTodayHandoverScopeKey();
  try {
    var state = PetrolWorkflow.derive(latestBusinessDayPayload);
    var step = viewedWorkflowStep ?? state.currentStep;
    if (step >= 5) {
      viewedWorkflowStep = null;
      renderTodayWorkspace(latestBusinessDayPayload);
      return;
    }
    if (step === 3 && !state.orderOnly) {
      var resolution = await requestTodayPriceDetailResolution(latestBusinessDayPayload?.business_date);
      if (resolution === "return") {
        await window.PetrolAppBridge.openTodayPriceDetail();
        return;
      }
      if (resolution === "stale") return;
    }
    if (currentTodayHandoverScopeKey() !== actionScope) return;
    viewedWorkflowStep = step + 1;
    renderTodayWorkspace(latestBusinessDayPayload);
  } finally {
    releaseAction();
  }
}

async function skipShiftReport() {
  if (!activeBusinessDate) {
    setMessage("warning", "请先选择要使用订单数据出报的业务日。");
    return;
  }
  var confirmed = window.confirm(
    "确认暂不上传班报？\n\n该业务日将跳过订单与班报核对，生成的报表仅基于订单数据。以后补传班报后，需要重新核对并重新生成报表。",
  );
  if (!confirmed) return;
  await fetchJson("/api/business-days/" + encodeURIComponent(activeBusinessDate) + "/skip-shift-report", { method: "POST" });
  viewedWorkflowStep = null;
  await loadDashboardDay(activeBusinessDate);
  setMessage("success", activeBusinessDate + " 已设置为仅订单数据出报。");
  showToast("success", "可继续生成订单版报表。");
}

function renderEmptyState(target, title, description) {
  if (!target) return;
  target.innerHTML = "";
  var empty = document.createElement("div");
  empty.className = "empty-state";
  var heading = document.createElement("strong");
  heading.textContent = title;
  var body = document.createElement("span");
  body.textContent = description;
  empty.appendChild(heading);
  empty.appendChild(body);
  target.appendChild(empty);
}

function historyStatusLabel(payload) {
  var status = payload.business_day_status || payload.status;
  if (payload.latest_report && payload.latest_report.needs_regeneration) return "班报已补传，需重新生成报表";
  if (payload.shift_report_mode === "skipped" && payload.latest_report && payload.latest_report.generated) return "订单版报表 · 待补班报";
  if (payload.shift_report_mode === "skipped") return "订单版待生成报表";
  if (status === "confirmed" && payload.latest_report && payload.latest_report.generated) return "已完成";
  if (status === "confirmed") return "待生成报表";
  if (payload.has_shift_report || payload.shift_report) return "待确认";
  return "待上传班报";
}

function renderBusinessDayHistory(rows) {
  if (!window.PetrolHistoryPage) return;
  window.PetrolHistoryPage.render(rows.map(function historyRowModel(payload) {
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

async function loadBusinessDayHistory() {
  if (window.PetrolHistoryPage) {
    window.PetrolHistoryPage.showList();
    window.PetrolHistoryPage.setLoading();
  }
  try {
    var result = await fetchJson("/api/business-day-history");
    var boundary = result.boundary || "08:00";
    var note = el("history-boundary-note");
    if (note) {
      note.textContent = "当前以 " + boundary + " 计算候选日期；每张订单表整体归入订单数最多的业务日。可在系统设置修改。";
    }
    var days = Array.isArray(result.days) ? result.days : [];
    renderBusinessDayHistory(days);
    return days;
  } catch (error) {
    if (window.PetrolHistoryPage) window.PetrolHistoryPage.setError(friendlyErrorMessage(error));
    return [];
  }
}

function renderHistorySection(section, payload) {
  var target = el("history-detail-content");
  var corrections = el("history-correction-tools");
  var results = el("history-results-app");
  var reportsApp = el("history-reports-app");
  var sourcesApp = el("history-sources-app");
  var attentionApp = el("history-attention-app");
  document.querySelectorAll("[data-history-section]").forEach(function update(button) {
    button.classList.toggle("active", button.dataset.historySection === section);
  });
  if (corrections) corrections.hidden = section !== "corrections";
  if (results) results.hidden = section !== "results";
  if (reportsApp) reportsApp.hidden = section !== "reports";
  if (sourcesApp) sourcesApp.hidden = section !== "sources";
  if (attentionApp) attentionApp.hidden = section !== "attention";
  if (target) target.hidden = section === "results" || section === "reports" || section === "sources" || section === "attention";
  target.replaceChildren();

  if (section === "results") {
    var summary = payload.summary || null;
    window.PetrolHistoryResults.render(summary ? {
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
    window.PetrolHistoryReports.render({ files: vueFiles, empty: reportEmpty });
    return;
  }

  if (section === "sources") {
    var sourceItems = (payload.source_batches || []).map(function sourceModel(source) {
      var shift = source.kind === "shift_report";
      return { id: source.id, shift: shift, name: source.filename || "来源文件", meta: "导入时间 " + (source.created_at || "--") + (shift ? " · 综合班报 · " + (source.gun_count || 0) + " 枪" : "") };
    });
    window.PetrolHistorySources.render({ items: sourceItems, empty: !sourceItems.length });
    return;
  }

  if (section === "attention") {
    var issueItems = (payload.reconciliation || []).filter(function isIssue(row) { return row.status !== "matched"; }).map(function issueModel(issue) {
      return { title: issue.label || "待核对事项", detail: issue.message || (issue.difference != null ? "差异 " + formatNumber(issue.difference) : "需要人工核对") };
    });
    window.PetrolHistoryAttention.render({ items: issueItems, empty: !issueItems.length });
    return;
  }

  // 进入历史业务日的修正区 = 明确的用户导航意图：通知补录编辑器切换并加载该日期。
  if (window.PetrolSupplementEditor && typeof window.PetrolSupplementEditor.selectDate === "function") {
    window.PetrolSupplementEditor.selectDate(payload.business_date);
  }
}

async function openHistoricalBusinessDay(date, section) {
  if (window.PetrolSupplementEditor?.guardNavigation
      && !(await window.PetrolSupplementEditor.guardNavigation())) return false;
  var requestToken = ++historyDetailRequestToken;
  var detail = el("history-day-detail");
  var target = el("history-detail-content");
  historicalBusinessDayPayload = null;
  if (window.PetrolHistoryPage) window.PetrolHistoryPage.hideForDetail();
  if (detail) detail.hidden = false;
  if (el("history-correction-tools")) el("history-correction-tools").hidden = true;
  renderEmptyState(target, "正在加载业务日详情", "请稍候，正在读取经营结果与数据来源。");
  try {
    var payload = await fetchJson(
      "/api/business-days/" + encodeURIComponent(date) + "/history-detail",
    );
    if (requestToken !== historyDetailRequestToken) return;
    historicalBusinessDayPayload = payload;
    renderHistorySection(section || "results", payload);
  } catch (error) {
    if (requestToken !== historyDetailRequestToken) return;
    historicalBusinessDayPayload = null;
    if (window.PetrolHistoryPage) window.PetrolHistoryPage.showList();
    if (detail) detail.hidden = true;
    throw error;
  }
}

async function deleteHistoricalSourceBatch(batchId) {
  var source = (historicalBusinessDayPayload && historicalBusinessDayPayload.source_batches || []).find(function findSource(item) {
    return item.id === batchId;
  });
  if (!source) return;
  var businessDate = historicalBusinessDayPayload.business_date;
  var batch = Object.assign({}, source, {
    business_dates: [businessDate],
    day_flags: {},
  });
  if (!confirmBatchDeletion(batch)) return;
  var payload = await fetchJson("/api/imports/" + encodeURIComponent(batchId), { method: "DELETE" });
  var message = payload.kind === "shift_report"
    ? "已删除班报导入记录“" + payload.filename + "”。" + shiftReportDeletionStatus(payload)
    : "已删除来源记录“" + payload.filename + "”。";
  showToast("success", message);
  var days = await loadBusinessDayHistory();
  await loadCurrentDashboard();
  await refreshHubBadges();
  var dayStillExists = days.some(function sameBusinessDay(day) {
    return day.business_date === businessDate;
  });
  if (dayStillExists) {
    await openHistoricalBusinessDay(businessDate, "sources");
  } else {
    historicalBusinessDayPayload = null;
    if (window.PetrolHistoryPage) window.PetrolHistoryPage.showList();
    if (el("history-day-detail")) el("history-day-detail").hidden = true;
  }
}

function escapeAttribute(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function settingsMapRows(kind, rows) {
  window.PetrolSettingsMapRows.render(kind, rows);
}

function setStationSettingsDirty(dirty) {
  stationSettingsDirty = Boolean(dirty);
  const dirtyHint = el("station-settings-dirty");
  const saveBar = el("settings-save-bar");
  const save = el("save-station-settings");
  const discard = el("discard-station-settings");
  if (dirtyHint) dirtyHint.hidden = !stationSettingsDirty;
  if (saveBar) saveBar.hidden = !stationSettingsDirty;
  if (save) save.disabled = !stationSettingsDirty;
  if (discard) discard.disabled = !stationSettingsDirty;
}

function markStationSettingsDirty() {
  setStationSettingsDirty(true);
  const status = el("station-settings-status");
  if (status) status.textContent = "有未保存修改。保存后仅影响以后新导入订单的业务日归属。";
}

function renderStationSettings(settings) {
  // 新设置状态会让旧站点列表响应失效；先用已知站点目录更新“当前”标记，
  // 随后再请求服务端的最新计数与活动状态。
  stationListRequestEpoch += 1;
  stationSettings = settings || null;
  if (!stationSettings) return;
  syncStationListActive(stationSettings.active_station || "");
  const density = stationSettings.density || {};
  const thresholds = stationSettings.thresholds || {};
  if (el("business-day-boundary")) el("business-day-boundary").value = stationSettings.business_day_boundary || "08:00";
  if (el("density-92")) el("density-92").value = density["92#"] === undefined || density["92#"] === null ? "" : density["92#"];
  if (el("density-95")) el("density-95").value = density["95#"] === undefined || density["95#"] === null ? "" : density["95#"];
  if (el("density-0")) el("density-0").value = density["0#"] === undefined || density["0#"] === null ? "" : density["0#"];
  if (el("tank-difference-threshold")) el("tank-difference-threshold").value = thresholds.tank_difference_liters === undefined || thresholds.tank_difference_liters === null ? "" : thresholds.tank_difference_liters;
  if (el("settings-payment-mapping")) {
    el("settings-payment-mapping").value = Object.entries(stationSettings.payment_mapping || {})
      .map(([keyword, target]) => `${keyword}=${target}`).join("\n");
  }
  settingsMapRows("gun", stationSettings.gun_map || []);
  settingsMapRows("tank", stationSettings.tank_map || []);
  const status = el("station-settings-status");
  if (status) status.textContent = "当前配置仅影响此后新导入订单的业务日归属；已保存业务日和历史报表不变。";
  setStationSettingsDirty(false);
}

function parsePaymentMapping(value) {
  return String(value || "").split("\n").reduce((mapping, line) => {
    const parts = line.split("=", 2);
    const keyword = parts[0] ? parts[0].trim() : "";
    const target = parts[1] ? parts[1].trim() : "";
    if (keyword && target) mapping[keyword] = target;
    return mapping;
  }, {});
}

async function loadStationSettings() {
  const requestEpoch = ++stationSettingsLoadEpoch;
  try {
    const payload = await fetchJson("/api/settings/station");
    if (requestEpoch !== stationSettingsLoadEpoch) return Boolean(stationSettings && stationSettings.active_station);
    // 丢弃其他较早发出的设置读取，避免其晚响应覆盖刚接受的状态。
    stationSettingsLoadEpoch += 1;
    renderStationSettings(payload.settings);
    if (window.PetrolSupplementEditor && window.PetrolSupplementEditor.syncInitialStation) {
      window.PetrolSupplementEditor.syncInitialStation(stationSettings && stationSettings.active_station || "");
    }
    renderStationSwitcher(payload.settings);
    await loadStationList();
    return true;
  } catch (error) {
    if (requestEpoch !== stationSettingsLoadEpoch) return Boolean(stationSettings && stationSettings.active_station);
    const status = el("station-settings-status");
    if (status) status.textContent = `读取配置失败：${error.message}`;
    return Boolean(stationSettings && stationSettings.active_station);
  }
}

function setStationManageStatus(text) {
  const status = el("station-manage-status");
  if (status) status.textContent = text || "";
}

function renderStationManagement(rows) {
  const list = Array.isArray(rows) ? rows : [];
  stationListSnapshot = list;
  const items = list.map((row) => ({
    name: row.station_name,
    active: Boolean(row.active),
    businessDayCount: Number(row.business_day_count || 0),
  }));
  window.PetrolStationManagementList.render(items);
}

function syncStationListActive(activeStation) {
  if (!Array.isArray(stationListSnapshot) || !stationListSnapshot.length) return;
  renderStationManagement(stationListSnapshot.map((row) => ({
    ...row,
    active: row.station_name === activeStation,
  })));
}

async function loadStationList() {
  if (!el("station-manage-list")) return false;
  const requestEpoch = ++stationListRequestEpoch;
  try {
    const payload = await fetchJson("/api/settings/stations");
    if (requestEpoch !== stationListRequestEpoch) return false;
    const activeStation = stationSettings && stationSettings.active_station || "";
    const stations = payload.stations || [];
    renderStationManagement(stations.map((row) => ({
      ...row,
      active: activeStation ? row.station_name === activeStation : Boolean(row.active),
    })));
    return true;
  } catch (error) {
    if (requestEpoch !== stationListRequestEpoch) return false;
    setStationManageStatus(`站点列表加载失败：${error.message}`);
    return false;
  }
}

async function addStation() {
  const input = el("new-station-name");
  const name = input?.value.trim() || "";
  if (!name) {
    setStationManageStatus("请填写新站点名称。");
    return;
  }
  const payload = await fetchJson("/api/settings/station");
  const stations = payload.settings.stations || [];
  if (stations.includes(name)) {
    setStationManageStatus(`站点 ${name} 已存在。`);
    return;
  }
  const settings = { ...payload.settings, stations: [...stations, name] };
  const response = await fetchJson("/api/settings/station", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings }),
  });
  stationSettingsLoadEpoch += 1;
  renderStationSettings(response.settings);
  renderStationSwitcher(response.settings);
  if (input) input.value = "";
  setStationManageStatus(`已新增站点 ${name}。`);
  logOperation("新增站点", name);
  await loadStationList();
}

async function deleteStation(name) {
  if (!name) return;
  if (!window.confirm(`确定删除站点「${name}」？仅删除配置，已有业务日数据的站点无法删除。`)) return;
  try {
    const response = await fetchJson(`/api/settings/stations/${encodeURIComponent(name)}`, { method: "DELETE" });
    stationSettingsLoadEpoch += 1;
    renderStationSettings(response.settings);
    renderStationSwitcher(response.settings);
    setStationManageStatus(`已删除站点 ${name}。`);
    logOperation("删除站点", name);
    await loadStationList();
  } catch (error) {
    setStationManageStatus(error.message.includes("已有业务日数据") ? "该站点已有业务日数据，无法删除" : `删除站点失败：${error.message}`);
  }
}

async function openDataDir() {
  const result = await fetchJson("/api/system/open-data-dir", { method: "POST" });
  const status = el("data-dir-status");
  if (status) status.textContent = `数据目录已打开：${result.path}`;
  showToast("success", "已在本机文件管理器中打开数据目录。");
  logOperation("打开数据目录", result.path);
}

async function createFullBackup() {
  const button = el("create-full-backup");
  const status = el("data-dir-status");
  if (button) button.disabled = true;
  if (status) status.textContent = "正在创建并校验完整恢复点…";
  try {
    const result = await fetchJson("/api/system/create-full-backup", { method: "POST" });
    if (status) status.textContent = `完整恢复点已创建：${result.path}（${result.file_count} 个文件）`;
    showToast("success", "完整恢复点已创建并通过校验。");
  } finally {
    if (button) button.disabled = false;
  }
}

async function saveStationSettings() {
  if (!stationSettings) await loadStationSettings();
  if (!stationSettings) throw new Error("站点配置尚未加载完成。");
  stationSettingsSaving = true;
  updateGlobalNav({ stationSwitcherDisabled: true });
  try {
    const boundaryInput = el("business-day-boundary");
    const density92Input = el("density-92");
    const density95Input = el("density-95");
    const density0Input = el("density-0");
    const thresholdInput = el("tank-difference-threshold");
    const paymentMappingInput = el("settings-payment-mapping");
    const settings = {
      ...stationSettings,
      business_day_boundary: boundaryInput ? boundaryInput.value : "",
      density: {
        "92#": Number(density92Input ? density92Input.value : ""),
        "95#": Number(density95Input ? density95Input.value : ""),
        "0#": Number(density0Input ? density0Input.value : ""),
      },
      thresholds: { tank_difference_liters: Number(thresholdInput ? thresholdInput.value : "") },
      payment_mapping: parsePaymentMapping(paymentMappingInput ? paymentMappingInput.value : ""),
    };
    const response = await fetchJson("/api/settings/station", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ settings }),
    });
    stationSettingsLoadEpoch += 1;
    renderStationSettings(response.settings);
    const status = el("station-settings-status");
    if (status) status.textContent = "站点配置已保存；新边界仅影响此后新导入订单的业务日归属，已保存业务日和历史报表不变。";
    showToast("success", "站点配置已保存。");
    await loadOperationLogs();
  } finally {
    stationSettingsSaving = false;
    updateGlobalNav({ stationSwitcherDisabled: false });
  }
}

async function discardStationSettings() {
  if (!stationSettingsDirty) return;
  await loadStationSettings();
  const status = el("station-settings-status");
  if (status) status.textContent = "已放弃未保存修改，已恢复为当前已保存配置。";
  showToast("info", "已放弃未保存修改。");
}

function rebuildBusinessDaysIsOpen() {
  const dialog = el("rebuild-business-days-dialog");
  return Boolean(dialog && !dialog.hidden);
}

function rebuildBusinessDaysFocusableElements() {
  const dialog = el("rebuild-business-days-dialog");
  if (!dialog) return [];
  return Array.from(dialog.querySelectorAll("button, input, select, textarea, [href]"))
    .filter((node) => !node.disabled && !node.hidden && !node.closest("[hidden]"));
}

function trapRebuildBusinessDaysFocus(event) {
  if (event.key !== "Tab" || !rebuildBusinessDaysIsOpen()) return;
  const elements = rebuildBusinessDaysFocusableElements();
  const dialog = el("rebuild-business-days-dialog");
  if (!elements.length) {
    event.preventDefault();
    if (dialog) dialog.focus();
    return;
  }
  const first = elements[0];
  const last = elements[elements.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function openRebuildBusinessDaysDialog() {
  if (stationSettingsDirty) {
    showToast("warning", "请先保存或放弃站点配置，再重新分析已导入订单。");
    return;
  }
  const dialog = el("rebuild-business-days-dialog");
  const backdrop = el("rebuild-business-days-backdrop");
  if (!dialog || !backdrop) return;
  rebuildBusinessDaysLastFocus = document.activeElement;
  rebuildBusinessDaysCompleted = false;
  const result = el("rebuild-business-days-result");
  if (result) result.textContent = "将按当前业务日开始时间重新归属所有已导入订单。";
  backdrop.hidden = false;
  dialog.hidden = false;
  window.setTimeout(() => {
    const cancel = el("rebuild-business-days-cancel");
    if (cancel) cancel.focus();
  }, 0);
}

function closeRebuildBusinessDaysDialog() {
  if (rebuildBusinessDaysBusy) return;
  const dialog = el("rebuild-business-days-dialog");
  const backdrop = el("rebuild-business-days-backdrop");
  if (dialog) dialog.hidden = true;
  if (backdrop) backdrop.hidden = true;
  if (rebuildBusinessDaysLastFocus && typeof rebuildBusinessDaysLastFocus.focus === "function") rebuildBusinessDaysLastFocus.focus();
  rebuildBusinessDaysLastFocus = null;
}

function rebuildBusinessDaysSummary(payload) {
  const dates = Array.isArray(payload.affected_dates) ? payload.affected_dates : [];
  const warnings = Array.isArray(payload.warnings) ? payload.warnings : [];
  const nonOrder = payload.non_order_data || {};
  const nonOrderParts = Object.keys(nonOrder).map((key) => `${key}：${Object.keys(nonOrder[key] || {}).length} 个业务日`);
  const pieces = [
    `已重新分析 ${payload.moved_orders || 0} 笔订单`,
    `未变动 ${payload.unchanged_orders || 0} 笔`,
    `当前边界 ${payload.boundary || "--"}`,
  ];
  if (dates.length) pieces.push(`涉及业务日：${dates.join("、")}`);
  if (nonOrderParts.length) pieces.push(`未移动的数据：${nonOrderParts.join("；")}`);
  if (warnings.length) pieces.push(`提示：${warnings.join("；")}`);
  return pieces.join("。") + "。";
}

async function rebuildOrderBusinessDays() {
  rebuildBusinessDaysBusy = true;
  const confirm = el("rebuild-business-days-confirm");
  const cancel = el("rebuild-business-days-cancel");
  const close = el("rebuild-business-days-close");
  [confirm, cancel, close].forEach((button) => { if (button) button.disabled = true; });
  let payload;
  try {
    payload = await fetchJson("/api/settings/rebuild-order-business-days", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true }),
    });
    const message = rebuildBusinessDaysSummary(payload);
    const result = el("rebuild-business-days-result");
    if (result) result.textContent = message;
    rebuildBusinessDaysCompleted = true;
    rebuildBusinessDaysBusy = false;
    [confirm, cancel, close].forEach((button) => { if (button) button.disabled = false; });
    closeRebuildBusinessDaysDialog();
    showToast("success", message);
    logOperation("重新分析已导入订单", message);
  } catch (error) {
    rebuildBusinessDaysBusy = false;
    [confirm, cancel, close].forEach((button) => { if (button) button.disabled = false; });
    const result = el("rebuild-business-days-result");
    if (result) result.textContent = `重新分析未完成：${friendlyErrorMessage(error)}`;
    toastError("重新分析未完成：", error);
    return;
  }
  try {
    await loadStationSettings();
    await loadCurrentDashboard();
  } catch (error) {
    const message = "数据已重新分析，页面刷新失败，请手动刷新。";
    const status = el("station-settings-status");
    if (status) status.textContent = message;
    showToast("warning", message);
  }
}

async function loadShiftForBusinessDay(businessDate, epochArg, dayEpochArg) {
  if (!businessDate) return true;
  // 子请求继承发起它的主业务日请求代次；不能在 await 之后读取新的全局代次，
  // 否则旧业务日的班报响应会错误地归属到新业务日。
  const epoch = epochArg === undefined ? stationSwitchEpoch : epochArg;
  const dayEpoch = dayEpochArg === undefined ? dayRequestEpoch : dayEpochArg;
  const stale = () => epoch !== stationSwitchEpoch || dayEpoch !== dayRequestEpoch;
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

function renderReconciliation(checks, targetId = "reconciliation-list") {
  const items = Array.isArray(checks) ? checks.map((check, index) => {
    if (check.status === "matched") return { key: `${index}-${check.label}`, label: check.label, status: "matched", message: "已对平" };
    if (check.status === "difference") return { key: `${index}-${check.label}`, label: check.label, status: "difference", message: `差异 ${money.format(check.difference)}` };
    return { key: `${index}-${check.label}`, label: check.label, status: "pending", message: check.message || "待补录或待确认" };
  }) : [];
  window.PetrolReconciliationList.render(targetId, items);
}

// ===== 经营分析：按需加载、过期响应丢弃、本地原始客户信息 =====
const analyticsV2 = PetrolAnalyticsUI.createState();
const analyticsControllers = { overview: null, customers: null, detail: null };
let analyticsCustomersPayload = null;
let analyticsSearchTimer = null;
let analyticsControlsReady = false;
let analyticsActiveMetric = "paid_amount";
let analyticsMonthlyMetric = "paid_amount";
let analyticsDashboardTab = "today";
let analyticsOverviewPayload = null;
let analyticsSelectedTrendDate = "";
let analyticsSelectedMonth = "";

const ANALYTICS_METRIC_LABELS = {
  paid_amount: { label: "实收金额", unit: "元" },
  fuel_paid_amount: { label: "油品实收", unit: "元" },
  fuel_order_count: { label: "油品订单数", unit: "单" },
  orders: { label: "订单数", unit: "单" },
  volume_liters: { label: "加油量", unit: "升" },
  average_ticket: { label: "平均客单", unit: "元" },
  average_volume_per_order: { label: "平均每单升数", unit: "升" },
  fuel_gross_amount: { label: "挂牌金额", unit: "元" },
  discount_amount: { label: "优惠金额", unit: "元" },
  discount_rate: { label: "优惠率", unit: "" },
  recharge_amount: { label: "充值金额", unit: "元" },
  store_amount: { label: "便利店实收", unit: "元" },
  repeat_customer_count: { label: "复购客户数", unit: "人" },
};

const ANALYTICS_TREND_METRICS = {
  paid_amount: { label: "实收金额", unit: "元" },
  volume_liters: { label: "销量", unit: "升" },
  fuel_order_count: { label: "订单", unit: "笔" },
};

function analyticsNode(tagName, className, text) {
  const node = document.createElement(tagName);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function analyticsMetricText(key, value) {
  const meta = ANALYTICS_METRIC_LABELS[key] || { unit: "" };
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  if (key === "discount_rate") return `${(Number(value) * 100).toFixed(2)}%`;
  return `${money.format(Number(value))}${meta.unit ? ` ${meta.unit}` : ""}`;
}

function analyticsFactText(value, unit, compactMoney) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return "—";
  if (compactMoney && Math.abs(number) >= 10000) {
    return `${(number / 10000).toFixed(number >= 100000 ? 1 : 2).replace(/\.0+$/, "")} 万元`;
  }
  return `${money.format(number)}${unit ? ` ${unit}` : ""}`;
}

function analyticsShortDate(value) {
  const parts = String(value || "").split("-");
  return parts.length === 3 ? `${Number(parts[1])}/${Number(parts[2])}` : String(value || "");
}

function renderAnalyticsTrend(target, series, key) {
  if (!target) return;
  const rows = Array.isArray(series) ? series : [];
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
        selected: row.business_date === analyticsSelectedTrendDate,
        height: Math.max(value > 0 ? 10 : 2, Math.round((value / maximum) * 100)),
        value: money.format(value),
        shortDate,
        marker,
        markerClass: value === maximum ? "high" : "low",
        title: `${shortDate}：${money.format(value)} ${meta.unit}，点击查看当日统计`,
      };
    }),
  };
  window.PetrolAnalyticsTrendChart.render(trendModel);
}

function renderAnalyticsTrendSelection(businessDate) {
  const target = el("analytics-trend-selection");
  if (!target) return;
  const rows = analyticsOverviewPayload && Array.isArray(analyticsOverviewPayload.daily_series)
    ? analyticsOverviewPayload.daily_series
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
  window.PetrolAnalyticsSelectionSummary.render("analytics-trend-selection", model);
}

function analyticsCollapsedRankRows(rows, valueKey, expanded, limit) {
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

function renderAnalyticsDonut(target, rows, valueKey, unit, secondaryKey, secondaryUnit) {
  if (!target) return;
  const source = Array.isArray(rows) ? rows : [];
  const total = source.reduce((sum, row) => sum + Number(row[valueKey] || 0), 0);
  const radius = 78;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  const slices = source.map((row, index) => {
    const value = Number(row[valueKey] || 0);
    const length = total ? value / total * circumference : 0;
    const slice = {
      key: `${index}-${row.name || "未标记"}`,
      color: palette[index % palette.length],
      dasharray: `${Math.max(0, length - 1)} ${circumference}`,
      dashoffset: String(-offset),
    };
    offset += length;
    return slice;
  });
  const model = {
    empty: !source.length || total <= 0,
    emptyNote: "当前业务日没有可展示的记录",
    unit,
    total: money.format(total),
    ariaLabel: `总计 ${money.format(total)} ${unit} 的构成环形图`,
    slices,
    items: source.map((row, index) => {
      const value = Number(row[valueKey] || 0);
      const secondaryText = secondaryKey ? ` · ${money.format(Number(row[secondaryKey] || 0))} ${secondaryUnit}` : "";
      return {
        key: `${index}-${row.name || "未标记"}`,
        color: palette[index % palette.length],
        name: row.name || "未标记",
        detail: `${money.format(value)} ${unit}${secondaryText} · ${Number(row.orders || 0)} 单`,
        percent: `${(value / total * 100).toFixed(1)}%`,
      };
    }),
  };
  window.PetrolAnalyticsDonut.render(target.id, model);
}

function analyticsChangeText(entry) {
  if (!entry || entry.absolute_change === null || entry.absolute_change === undefined) return "无上期数据";
  const relative = entry.relative_change;
  if (relative === null || relative === undefined) return "较前 30 日 —";
  const percent = Number(relative) * 100;
  return `较前 30 日 ${percent > 0 ? "+" : ""}${percent.toFixed(1)}%`;
}

function renderAnalyticsEfficiency(target, summary, businessDayCount) {
  if (!target) return;
  target.textContent = "";
  if (!summary || !businessDayCount) {
    analyticsSetState(target, "analytics-efficiency-grid", "empty-state", "暂无效率指标", "当前范围没有有订单业务日");
    return;
  }
  target.className = "analytics-efficiency-grid";
  const metrics = [
    ["平均客单", analyticsFactText(summary.average_ticket, "元", false)],
    ["平均每单升数", analyticsFactText(summary.average_volume_per_order, "升", false)],
    ["日均实收", analyticsFactText(Number(summary.paid_amount || 0) / businessDayCount, "元", true)],
    ["日均销量", analyticsFactText(Number(summary.volume_liters || 0) / businessDayCount, "升", false)],
  ];
  metrics.forEach(([label, value]) => {
    const item = analyticsNode("div", "analytics-efficiency-item");
    item.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
    target.appendChild(item);
  });
}

function renderAnalyticsRevenueMix(summary) {
  const target = el("analytics-revenue-mix");
  if (!target) return;
  const rows = [
    ["油品实收", Number(summary.fuel_paid_amount || 0)],
    ["便利店实收", Number(summary.store_amount || 0)],
    ["充值金额", Number(summary.recharge_amount || 0)],
  ].filter((row) => row[1] > 0);
  const total = rows.reduce((sum, row) => sum + row[1], 0);
  if (el("analytics-revenue-total")) el("analytics-revenue-total").textContent = `${money.format(total)} 元`;
  target.textContent = "";
  if (!total) {
    analyticsSetState(target, "analytics-revenue-mix", "empty-state", "暂无收入构成", "当前业务日没有可展示的金额");
    return;
  }
  target.className = "analytics-revenue-mix";
  const track = analyticsNode("div", "analytics-revenue-track");
  track.setAttribute("role", "img");
  track.setAttribute("aria-label", `当日收入构成，总计 ${money.format(total)} 元`);
  rows.forEach((row, index) => {
    const segment = analyticsNode("span", "analytics-revenue-segment");
    segment.style.width = `${row[1] / total * 100}%`;
    segment.style.backgroundColor = palette[index % palette.length];
    segment.title = `${row[0]} ${money.format(row[1])} 元`;
    track.appendChild(segment);
  });
  const legend = analyticsNode("div", "analytics-revenue-legend");
  rows.forEach((row, index) => {
    const item = analyticsNode("div", "analytics-revenue-legend-item");
    const dot = analyticsNode("i", "analytics-donut-dot");
    dot.style.backgroundColor = palette[index % palette.length];
    item.append(dot, analyticsNode("span", "", row[0]), analyticsNode("strong", "", `${money.format(row[1])} 元`), analyticsNode("b", "", `${(row[1] / total * 100).toFixed(1)}%`));
    legend.appendChild(item);
  });
  target.append(track, legend);
}

function renderAnalyticsToday(payload) {
  // Vue owns the read-only current-day summary. The native page still owns the
  // overview request, business rules, and all chart interactions below.
  if (window.PetrolAnalyticsToday) window.PetrolAnalyticsToday.render(payload);
  const breakdowns = payload.fact_breakdowns || {};
  const oilTotal = (breakdowns.oil || []).reduce((sum, row) => sum + Number(row.volume_liters || 0), 0);
  const paymentTotal = (breakdowns.payment || []).reduce((sum, row) => sum + Number(row.paid_amount || 0), 0);
  if (el("analytics-oil-total")) el("analytics-oil-total").textContent = `${money.format(oilTotal)} 升`;
  if (el("analytics-payment-total")) el("analytics-payment-total").textContent = `${money.format(paymentTotal)} 元`;
  renderAnalyticsDonut(el("analytics-oil-breakdown"), breakdowns.oil, "volume_liters", "升", "paid_amount", "元");
  renderAnalyticsDonut(el("analytics-payment-chart"), breakdowns.payment, "paid_amount", "元");
}

function renderAnalyticsRollingOverview(payload) {
  // Vue owns this read-only rollup; the native page still owns the overview
  // request and the selectable 7-day / monthly charts that follow it.
  if (window.PetrolAnalyticsRolling) window.PetrolAnalyticsRolling.render(payload);
}

function analyticsMonthLabel(value) {
  const parts = String(value || "").split("-");
  return parts.length === 2 ? `${Number(parts[1])}月` : String(value || "");
}

function renderAnalyticsMonthlySelection(month) {
  const target = el("analytics-monthly-selection");
  const rows = analyticsOverviewPayload && Array.isArray(analyticsOverviewPayload.monthly_series) ? analyticsOverviewPayload.monthly_series : [];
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
  window.PetrolAnalyticsSelectionSummary.render("analytics-monthly-selection", model);
}

function renderAnalyticsMonthlyTrend(payload) {
  const target = el("analytics-monthly-chart");
  if (!target) return;
  const rows = Array.isArray(payload.monthly_series) ? payload.monthly_series : [];
  const valid = rows.filter((row) => row.has_data && Number.isFinite(Number(row[analyticsMonthlyMetric])));
  const meta = ANALYTICS_TREND_METRICS[analyticsMonthlyMetric] || ANALYTICS_TREND_METRICS.paid_amount;
  const maximum = Math.max(...valid.map((row) => Number(row[analyticsMonthlyMetric])), 1);
  const points = rows.map((row, index) => ({
    row,
    x: 35 + index * (1030 / Math.max(rows.length - 1, 1)),
    y: row.has_data ? 235 - Number(row[analyticsMonthlyMetric] || 0) / maximum * 190 : null,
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
    points: points.map((point) => ({ month: point.row.month, x: point.x.toFixed(1), y: point.y === null ? "" : point.y.toFixed(1), hasData: point.y !== null, selected: point.row.month === analyticsSelectedMonth })),
    labels: points.map((point) => ({
      month: point.row.month,
      label: analyticsMonthLabel(point.row.month),
      hasData: Boolean(point.row.has_data),
      selected: point.row.month === analyticsSelectedMonth,
      title: point.row.has_data ? `${point.row.month}：${money.format(Number(point.row[analyticsMonthlyMetric]))} ${meta.unit}` : "",
    })),
  };
  window.PetrolAnalyticsMonthlyChart.render(monthlyModel);
  renderAnalyticsMonthlySelection(analyticsSelectedMonth);
}

function showAnalyticsDashboardTab(value, focus) {
  analyticsDashboardTab = PetrolAnalyticsUI.normalizeDashboardTab(value);
  document.querySelectorAll("[data-analytics-dashboard-tab]").forEach((button) => {
    const selected = button.dataset.analyticsDashboardTab === analyticsDashboardTab;
    button.setAttribute("aria-selected", selected ? "true" : "false");
    button.tabIndex = selected ? 0 : -1;
    if (selected && focus) button.focus();
  });
  const todayPanel = el("analytics-today-panel");
  const trendsPanel = el("analytics-trends-panel");
  if (todayPanel) todayPanel.hidden = analyticsDashboardTab !== "today";
  if (trendsPanel) trendsPanel.hidden = analyticsDashboardTab !== "trends";
}

function analyticsActiveView() {
  const panel = document.querySelector('[data-view="analytics"].active, [data-view="customer-analysis"].active');
  return panel ? panel.dataset.view : "";
}

function analyticsViewIsActive() {
  return Boolean(analyticsActiveView());
}

// 每个请求域独立的 AbortController + 序号：新请求中止并丢弃旧响应。
function analyticsBeginScope(scope) {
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

function analyticsAbortAll() {
  Object.keys(analyticsControllers).forEach((scope) => {
    if (analyticsControllers[scope]) {
      try { analyticsControllers[scope].abort(); } catch { /* 忽略重复中止 */ }
      analyticsControllers[scope] = null;
    }
  });
}

function analyticsIsAbort(error) {
  return Boolean(error && error.name === "AbortError");
}

function analyticsSetState(target, baseClass, stateClass, title, note) {
  if (!target) return;
  // These roots are owned by Vue after their first render.  Clearing them here
  // removes Vue's anchors, so a later component update/unmount can no longer
  // reconcile the tree.  Keep the native renderer as the compatibility
  // fallback, but ask the island to transition its own state when available.
  if (typeof window !== "undefined") {
    if (target.id === "analytics-trend-chart" && window.PetrolAnalyticsTrendChart?.setState?.(title, note)) return;
    if (target.id === "analytics-monthly-chart" && window.PetrolAnalyticsMonthlyChart?.setState?.(title, note)) return;
    if ((target.id === "analytics-oil-breakdown" || target.id === "analytics-payment-chart")
      && window.PetrolAnalyticsDonut?.setState?.(target.id, title, note)) return;
  }
  target.className = `${baseClass} ${stateClass || ""}`.trim();
  target.textContent = "";
  target.append(analyticsNode("strong", "", title), analyticsNode("span", "", note));
}

function analyticsRetryButton(scope) {
  const button = analyticsNode("button", "secondary-button", "重试");
  button.type = "button";
  button.dataset.analyticsRetry = scope;
  return button;
}

function renderAnalyticsLoading() {
  if (window.PetrolAnalyticsToday) window.PetrolAnalyticsToday.setLoading();
  if (window.PetrolAnalyticsRolling) window.PetrolAnalyticsRolling.setLoading();
  if (window.PetrolAnalyticsTrendDetails) window.PetrolAnalyticsTrendDetails.setLoading();
  if (window.PetrolAnalyticsQualityPanel) window.PetrolAnalyticsQualityPanel.setLoading();
  if (el("analytics-scope-text")) el("analytics-scope-text").textContent = "分析范围：正在读取";
  if (el("analytics-scope-status")) el("analytics-scope-status").textContent = "正在加载";
  ["analytics-oil-total", "analytics-payment-total"].forEach((id) => {
    if (el(id)) el(id).textContent = "—";
  });
  analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "正在加载", "");
  if (el("analytics-customer-metrics")) el("analytics-customer-metrics").textContent = "";
  renderAnalyticsTrendSelection("");
  renderAnalyticsMonthlySelection("");
  renderCustomerActionTabs(null);
}

function renderAnalyticsOverviewError(error) {
  if (window.PetrolAnalyticsToday) window.PetrolAnalyticsToday.setError(friendlyErrorMessage(error));
  if (window.PetrolAnalyticsRolling) window.PetrolAnalyticsRolling.setError(friendlyErrorMessage(error));
  if (window.PetrolAnalyticsTrendDetails) window.PetrolAnalyticsTrendDetails.setError(friendlyErrorMessage(error));
  if (window.PetrolAnalyticsQualityPanel) window.PetrolAnalyticsQualityPanel.setError(friendlyErrorMessage(error));
  if (el("analytics-scope-status")) el("analytics-scope-status").textContent = "加载失败";
  analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-rolling-kpis"), "analytics-rolling-kpi-grid", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "加载失败", "请点击重试");
}

function renderAnalyticsQuality(payload) {
  const quality = payload.data_quality || {};
  const recentDates = Array.isArray(quality.recent_dates) ? quality.recent_dates : [];
  if (el("analytics-scope-text")) {
    el("analytics-scope-text").textContent = `分析范围：最近 ${recentDates.length} 个有订单业务日 · 截至 ${quality.cutoff || "—"}`;
  }
  if (el("analytics-scope-status")) {
    const recentMissing = Number(quality.recent_missing_count || 0);
    el("analytics-scope-status").textContent = recentMissing
      ? `${recentDates.length} 个业务日 · 缺失 ${recentMissing} 天`
      : `${recentDates.length} 个业务日 · 无缺失`;
    el("analytics-scope-status").classList.toggle("warning", recentMissing > 0);
  }
  if (!quality.confirmed_day_count) {
    if (window.PetrolAnalyticsToday) window.PetrolAnalyticsToday.render(payload);
    if (window.PetrolAnalyticsRolling) window.PetrolAnalyticsRolling.render(payload);
    if (window.PetrolAnalyticsQualityPanel) window.PetrolAnalyticsQualityPanel.render({ hasData: false, attentionItems: [] });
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
  if (window.PetrolAnalyticsQualityPanel) window.PetrolAnalyticsQualityPanel.render({
    hasData: true,
    qualityItems: qualityItems.map(([label, value]) => ({ label, value })),
    attentionItems,
    missingDates: (quality.recent_missing_dates || []).join("、"),
    sampleWarning: !quality.sample_sufficient,
  });
}

function renderAnalyticsSummary(payload) {
  const quality = payload.data_quality || {};
  if (!quality.confirmed_day_count) {
    renderAnalyticsTrendDetails(payload);
    analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "暂无数据", "请先导入订单明细");
    return;
  }
  renderAnalyticsToday(payload);
  renderAnalyticsRollingOverview(payload);
  renderAnalyticsMonthlyTrend(payload);
  const summary = payload.recent_summary || {};
  const currentDate = payload.current_business_date || quality.cutoff || "—";
  if (el("analytics-structure-date")) el("analytics-structure-date").textContent = `${currentDate} 数据`;
  if (el("analytics-revenue-value")) el("analytics-revenue-value").textContent = analyticsFactText(summary.paid_amount, "元", true);
  if (el("analytics-volume-value")) el("analytics-volume-value").textContent = analyticsFactText(summary.volume_liters, "升", false);
  if (el("analytics-orders-value")) el("analytics-orders-value").textContent = analyticsFactText(summary.fuel_order_count, "笔", false);
  if (el("analytics-customers-value")) el("analytics-customers-value").textContent = analyticsFactText((payload.customer_metrics || {}).annual_unique, "位", false);

  renderAnalyticsTrend(el("analytics-trend-chart"), payload.daily_series, analyticsActiveMetric);
  renderAnalyticsTrendSelection(analyticsSelectedTrendDate);

  renderAnalyticsTrendDetails(payload);

  const breakdowns = payload.fact_breakdowns || {};
  const oilTotal = (breakdowns.oil || []).reduce((sum, row) => sum + Number(row.volume_liters || 0), 0);
  const paymentTotal = (breakdowns.payment || []).reduce((sum, row) => sum + Number(row.paid_amount || 0), 0);
  if (el("analytics-oil-total")) el("analytics-oil-total").textContent = `${money.format(oilTotal)} 升`;
  if (el("analytics-payment-total")) el("analytics-payment-total").textContent = `${money.format(paymentTotal)} 元`;
  renderAnalyticsDonut(el("analytics-oil-breakdown"), breakdowns.oil, "volume_liters", "升", "paid_amount", "元");
  renderAnalyticsDonut(el("analytics-payment-chart"), breakdowns.payment, "paid_amount", "元");

  const customerTarget = el("analytics-customer-metrics");
  if (customerTarget) {
    customerTarget.textContent = "";
  }
}

function renderAnalyticsComparison(payload) {
  renderAnalyticsTrendDetails(payload);
}

function analyticsTrendSummaryItems(summary) {
  return ["paid_amount", "fuel_paid_amount", "recharge_amount", "store_amount", "discount_amount", "average_ticket"].map((key) => ({
    label: ANALYTICS_METRIC_LABELS[key].label,
    value: analyticsMetricText(key, summary[key]),
  }));
}

function renderAnalyticsTrendDetails(payload) {
  if (!window.PetrolAnalyticsTrendDetails) return;
  const quality = payload.data_quality || {};
  const comparison = payload.comparison || {};
  const summaryItems = quality.confirmed_day_count ? analyticsTrendSummaryItems(payload.recent_summary || {}) : [];
  const comparisonNote = `最近 ${(quality.recent_dates || []).length} 个 vs 此前 ${(quality.previous_dates || []).length} 个有订单业务日`;
  if (!quality.sample_sufficient) {
    window.PetrolAnalyticsTrendDetails.render({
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
    window.PetrolAnalyticsTrendDetails.render({ summaryItems, comparisonTitle: "暂无可对比数据", comparisonNote: "需要至少一个有订单业务日。", comparisonItems: [] });
    return;
  }
  const comparisonItems = keys.map((key) => {
    const meta = ANALYTICS_METRIC_LABELS[key];
    const change = comparison[key] || {};
    let changeText = "—";
    if (change.absolute_change !== null && change.absolute_change !== undefined) {
      const absolute = key === "discount_rate" ? `${(Number(change.absolute_change) * 100).toFixed(2)} 个百分点` : `${money.format(Number(change.absolute_change))} ${meta.unit}`.trim();
      const relative = change.relative_change === null || change.relative_change === undefined ? "" : `（${(Number(change.relative_change) * 100).toFixed(2)}%）`;
      changeText = `${Number(change.absolute_change) > 0 ? "+" : ""}${absolute}${relative}`;
    }
    return {
      label: meta.label,
      recent: analyticsMetricText(key, change.recent),
      previous: analyticsMetricText(key, change.previous),
      change: changeText,
      changeClass: Number(change.absolute_change) > 0 ? "up" : (Number(change.absolute_change) < 0 ? "down" : ""),
    };
  });
  window.PetrolAnalyticsTrendDetails.render({ summaryItems, comparisonNote, comparisonItems });
}

function renderAnalyticsInsights(payload) {
  const list = el("analytics-insights");
  if (!list) return;
  const insights = Array.isArray(payload.insights) ? payload.insights : [];
  if (!insights.length) {
    analyticsSetState(list, "analytics-insights", "empty-state", "暂无结论", "当前数据不足以判断原因。");
    return;
  }
  list.className = "analytics-insights";
  list.textContent = "";
  insights.forEach((insight) => {
    const item = analyticsNode("li", insight.metric === "sample_size" ? "analytics-insight warning" : "analytics-insight");
    item.appendChild(analyticsNode("span", "", insight.message || "当前数据不足以判断原因。"));
    list.appendChild(item);
  });
}

function renderCustomerActionTabs(summary) {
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
  if (!window.PetrolCustomerWorkbench || !window.PetrolCustomerWorkbench.renderTabs(tabItems)) {
    target.textContent = "";
    PetrolAnalyticsUI.ACTIONS.forEach((definition) => {
    const info = (summary || {})[definition.key] || {};
    const active = analyticsV2.actionType === definition.key;
    const button = analyticsNode("button", `customer-action-tab${active ? " active" : ""}${info.available === false ? " unavailable" : ""}`);
    button.type = "button";
    button.dataset.customerAction = definition.key;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", active ? "true" : "false");
    const count = info.available === false ? "暂不可判断" : `${Number(info.recommended_count || 0)} 位`;
    button.append(analyticsNode("strong", "", definition.label), analyticsNode("span", "", count));
    target.appendChild(button);
    });
  }
  const selected = (summary || {})[analyticsV2.actionType] || {};
  const intro = el("customer-action-intro");
  if (intro) {
    intro.textContent = "";
    intro.append(analyticsNode("strong", "", selected.goal || "当前分组暂无行动说明"), analyticsNode("span", "", selected.available === false ? selected.message : `候选 ${Number(selected.candidate_count || 0)} 位，当前推荐 ${Number(selected.recommended_count || 0)} 位。`));
  }
  if (el("customer-action-rule")) el("customer-action-rule").textContent = selected.rule || "当前数据不足，暂不能判断该分组。";
}

function renderAnalyticsTemporary(payload) {
  if (!window.PetrolAnalyticsTemporaryObservation) return;
  const observation = payload.temporary_observations || {};
  const dates = Array.isArray(observation.dates) ? observation.dates : [];
  if (!dates.length) {
    window.PetrolAnalyticsTemporaryObservation.render(null);
    return;
  }
  const items = [
    ["业务日", dates.join("、")],
    ["油品实收", analyticsMetricText("fuel_paid_amount", observation.fuel_paid_amount)],
    ["油品订单数", analyticsMetricText("fuel_order_count", observation.fuel_order_count)],
    ["加油量", analyticsMetricText("volume_liters", observation.volume_liters)],
    ["充值金额", analyticsMetricText("recharge_amount", observation.recharge_amount)],
  ].map(([label, value]) => ({ label, value }));
  window.PetrolAnalyticsTemporaryObservation.render({ message: observation.message || "", items });
}

function renderAnalyticsOverview(payload) {
  analyticsOverviewPayload = payload;
  analyticsV2.cutoff = (payload.data_quality && payload.data_quality.cutoff) || "";
  if (analyticsSelectedTrendDate && !(payload.daily_series || []).some((row) => row.business_date === analyticsSelectedTrendDate)) {
    analyticsSelectedTrendDate = "";
  }
  if (analyticsSelectedMonth && !(payload.monthly_series || []).some((row) => row.month === analyticsSelectedMonth && row.has_data)) {
    analyticsSelectedMonth = "";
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
  if (el("customer-sample-note")) el("customer-sample-note").textContent = `最近 ${Number(model.action_window_business_days || 0)} 个有订单业务日：${model.action_window_from || "—"} 至 ${model.action_window_to || "—"}。${model.sample_message || ""}`;
  const platformEntry = el("customer-platform-entry");
  if (platformEntry) { const count = platformEntry.querySelector("strong"); if (count) count.textContent = String(Number(intelligence.platform_account_count || 0)); }
}

function renderAnalyticsCustomerListMessage(title, note) {
  return window.PetrolCustomerWorkbench.renderList({ items: [], emptyTitle: title, emptyNote: note || "" });
}

function renderAnalyticsCustomersLoading() {
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "正在加载客户名单…";
  renderAnalyticsCustomerListMessage("正在加载", "客户名单读取中。");
  const detail = el("customer-detail-content");
  if (detail && !analyticsV2.selectedCustomerId) { disposeCustomerDetailVue(); detail.textContent = ""; detail.append(analyticsNode("div", "analytics-customer-empty empty-state", "正在读取客户详情…")); }
}

function renderAnalyticsCustomersError(error) {
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "客户名单加载失败";
  window.PetrolCustomerWorkbench.renderList({ items: [], emptyTitle: "客户名单加载失败", emptyNote: friendlyErrorMessage(error), retryAction: "customers" });
}

function customerSummaryMetric(label, value) {
  const item = analyticsNode("div", "analytics-customer-summary-metric");
  item.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
  return item;
}

// Customer detail is assembled from several small Vue islands.  The legacy
// renderer still replaces the detail body between customers, so explicitly
// unmount the islands while their DOM anchors are present before that happens.
function disposeCustomerDetailVue() {
  if (typeof window === "undefined") return;
  [
    "PetrolCustomerProfile",
    "PetrolCustomerRecommendation",
    "PetrolCustomerRfm",
    "PetrolCustomerFollowupSummary",
    "PetrolCustomerDetailData",
    "PetrolCustomerTrend",
    "PetrolCustomerFollowupHistory",
  ].forEach((name) => window[name]?.dispose?.());
}

function updateCustomerDetailNavigation(items) {
  const workspace = el("customer-master-detail");
  if (workspace) workspace.classList.toggle("mobile-detail-open", analyticsV2.mobileDetailOpen);
}

function renderAnalyticsCustomers(payload) {
  const list = el("analytics-customer-list");
  if (!list) return;
  const items = Array.isArray(payload.items) ? payload.items : [];
  const summary = payload.summary || {};
  const total = Number(summary.candidate_count == null ? items.length : summary.candidate_count || 0);
  analyticsCustomersPayload = payload;
  const viewLabel = PetrolAnalyticsUI.actionLabel(analyticsV2.actionType) || "推荐名单";
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = summary.available === false ? `${viewLabel} · 暂不可判断` : `${viewLabel} · 推荐 ${items.length} 位${total > items.length ? `（候选 ${total} 位）` : ""}`;
  const listModel = {
    items: items.map((item) => ({
      customerId: item.customer_id,
      selected: analyticsV2.selectedCustomerId === item.customer_id,
      identity: item.customer_id || "未命名客户",
      plate: item.plate || "车牌未记录",
      tags: (item.fact_tag_labels || []).slice(0, 2).join(" · ") || item.rfm_segment_label || "分群待判断",
      lastVisit: `最近到站 ${item.last_business_date || "—"}`,
      total: `累计 ${Number(item.orders || 0)} 次 · ${money.format(Number(item.fuel_paid_amount || 0))} 元`,
    })),
    emptyTitle: summary.available === false ? "当前暂不可判断" : "当前分组暂无推荐",
    emptyNote: summary.message || "可切换其他推荐分组查看。查询指定客户请使用手机号查询。",
  };
  window.PetrolCustomerWorkbench.renderList(listModel);
  updateCustomerDetailNavigation(items);
}

function loadAnalyticsCustomers() {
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
        const detail = el("customer-detail-content");
        if (detail) {
          disposeCustomerDetailVue();
          detail.textContent = "";
          const empty = analyticsNode("div", "analytics-customer-empty empty-state");
          empty.append(analyticsNode("strong", "", "当前分组暂无推荐"), analyticsNode("span", "", "可切换其他推荐分组，或使用手机号查询指定客户。"));
          detail.appendChild(empty);
        }
      }
      let selectedDefaultCustomer = false;
      if (items.length && !analyticsV2.selectedCustomerId) {
        PetrolAnalyticsUI.selectCustomer(analyticsV2, items[0].customer_id);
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

function renderCustomerLookupRows(target, items, emptyMessage, onSelect) {
  const selectable = typeof onSelect === "function";
  const model = {
    emptyMessage,
    onSelect: selectable ? onSelect : null,
    items: (Array.isArray(items) ? items : []).map((item, index) => ({
      key: `${item.customer_id || item.phone || "customer"}-${index}`,
      customerId: item.customer_id || "",
      selectable: selectable && Boolean(item.customer_id),
      identity: item.customer_id || maskCustomerPhone(item.phone) || "未命名客户",
      contact: `${maskCustomerPhone(item.phone) || "手机号未记录"}${item.plate ? ` · ${item.plate}` : ""}`,
      facts: `最近到站 ${item.last_business_date || "—"} · 累计 ${Number(item.orders || 0)} 次 · ${money.format(Number(item.fuel_paid_amount || 0))} 元`,
    })),
  };
  window.PetrolCustomerLookupResults.render(target.id, model);
}

function clearCustomerLookupRows() {
  const target = el("customer-lookup-results");
  if (!target) return;
  window.PetrolCustomerLookupResults.clear(target.id);
}

function setCustomerLookupError(message) {
  const error = el("customer-lookup-error");
  if (!error) return;
  error.textContent = message || "";
  error.hidden = !message;
}

function openCustomerLookup() {
  PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  if (el("customer-lookup-panel")) el("customer-lookup-panel").hidden = false;
  if (el("customer-lookup-backdrop")) el("customer-lookup-backdrop").hidden = false;
  setCustomerLookupError("");
  if (el("customer-lookup-status")) el("customer-lookup-status").textContent = "输入客户编号、手机号、卡号或车牌后查询。";
  clearCustomerLookupRows();
  if (el("customer-lookup-input")) { el("customer-lookup-input").value = ""; el("customer-lookup-input").focus(); }
}

function closeCustomerLookup() {
  PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  if (el("customer-lookup-panel")) el("customer-lookup-panel").hidden = true;
  if (el("customer-lookup-backdrop")) el("customer-lookup-backdrop").hidden = true;
  if (el("customer-phone-lookup-open")) el("customer-phone-lookup-open").focus();
}

function loadCustomerLookup() {
  const target = el("customer-lookup-results");
  const query = String(el("customer-lookup-input")?.value || "").trim();
  setCustomerLookupError("");
  clearCustomerLookupRows();
  if (!query) {
    setCustomerLookupError("请输入客户编号、手机号、卡号或车牌。");
    if (el("customer-lookup-status")) el("customer-lookup-status").textContent = "尚未查询。";
    return;
  }
  if (!target) return;
  if (el("customer-lookup-status")) el("customer-lookup-status").textContent = "正在查询客户…";
  const token = PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  const queryState = { ...analyticsV2, searchQuery: query };
  fetchJson(`/api/analytics/customer-search?${PetrolAnalyticsUI.buildSearchQuery(queryState)}`).then((payload) => {
    const panel = el("customer-lookup-panel");
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "search", token) || !panel || panel.hidden) return;
    const items = Array.isArray(payload.items) ? payload.items : [];
    const total = Number.isFinite(Number(payload.total)) ? Number(payload.total) : items.length;
    if (el("customer-lookup-status")) el("customer-lookup-status").textContent = total
      ? `找到 ${total} 位匹配客户`
      : "没有找到匹配的客户";
    renderCustomerLookupRows(target, items, "没有找到匹配的客户", openCustomerDetailFromLookup);
  }).catch((error) => {
    const panel = el("customer-lookup-panel");
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "search", token) || !panel || panel.hidden) return;
    if (el("customer-lookup-status")) el("customer-lookup-status").textContent = "客户查询失败";
    setCustomerLookupError(friendlyErrorMessage(error));
    renderCustomerLookupRows(target, [], "查询未完成，请稍后重试");
  });
}

function openCustomerDetailFromLookup(customerId) {
  if (!customerId) return;
  closeCustomerLookup();
  const focusDetail = () => focusCustomerDetailPane();
  const pending = selectAnalyticsCustomer(customerId);
  if (pending && typeof pending.then === "function") pending.then(focusDetail, focusDetail);
  else focusDetail();
}

function focusCustomerDetailPane() {
  const pane = el("customer-detail-pane");
  if (!pane || typeof pane.focus !== "function") return;
  if (typeof pane.hasAttribute === "function" && !pane.hasAttribute("tabindex")) pane.setAttribute("tabindex", "-1");
  pane.focus();
}

function closeCustomerPlatformAccounts() {
  if (el("customer-platform-panel")) el("customer-platform-panel").hidden = true;
  if (el("customer-platform-backdrop")) el("customer-platform-backdrop").hidden = true;
  if (el("customer-platform-entry")) el("customer-platform-entry").focus();
}

function loadCustomerPlatformAccounts() {
  const panel = el("customer-platform-panel"); const backdrop = el("customer-platform-backdrop"); const target = el("customer-platform-list");
  if (!panel || !target) return;
  panel.hidden = false; if (backdrop) backdrop.hidden = false; target.textContent = "正在读取…";
  if (el("customer-platform-close")) el("customer-platform-close").focus();
  const token = PetrolAnalyticsUI.beginRequest(analyticsV2, "platform");
  fetchJson(`/api/analytics/customers?account_type=platform&page_size=20${analyticsV2.cutoff ? `&cutoff=${encodeURIComponent(analyticsV2.cutoff)}` : ""}`).then((payload) => {
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "platform", token)) return;
    renderCustomerLookupRows(target, payload.items || [], "没有识别到疑似平台账户");
  }).catch((error) => {
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "platform", token)) return;
    target.textContent = friendlyErrorMessage(error);
  });
}

function loadAnalyticsOverview(onLoaded) {
  analyticsV2.cutoff = "";
  analyticsSelectedTrendDate = "";
  renderAnalyticsLoading();
  const scope = analyticsBeginScope("overview");
  const query = PetrolAnalyticsUI.buildOverviewQuery(analyticsV2);
  fetchJson(`/api/analytics/overview${query ? `?${query}` : ""}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "overview", scope.token)) return;
      renderAnalyticsOverview(payload);
      if (typeof onLoaded === "function") onLoaded(payload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "overview", scope.token)) return;
      renderAnalyticsOverviewError(error);
      if (el("customer-sample-note")) el("customer-sample-note").textContent = "客户分析范围读取失败，请重试。";
    });
}

function loadAnalyticsDashboard() {
  if (!document.querySelector('[data-view="analytics"]')) return;
  ensureAnalyticsControls();
  showAnalyticsDashboardTab(analyticsDashboardTab, false);
  loadAnalyticsOverview();
}

function loadCustomerAnalysisView() {
  if (!document.querySelector('[data-view="customer-analysis"]')) return;
  ensureAnalyticsControls();
  loadAnalyticsOverview((payload) => {
    const summary = { ...(payload.customer_intelligence?.action_summary || {}), __total: Number(payload.customer_intelligence?.model?.personal_customer_count || 0) };
    analyticsV2.actionType = PetrolAnalyticsUI.selectDefaultAction(summary);
    renderCustomerActionTabs(summary);
    loadAnalyticsCustomers();
  });
}

function ensureAnalyticsControls() {
  if (analyticsControlsReady) return;
  analyticsControlsReady = true;
  document.querySelectorAll("[data-analytics-dashboard-tab]").forEach((button) => {
    button.addEventListener("click", () => showAnalyticsDashboardTab(button.dataset.analyticsDashboardTab, false));
    button.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      showAnalyticsDashboardTab(PetrolAnalyticsUI.nextDashboardTab(analyticsDashboardTab, event.key), true);
    });
  });
  document.querySelectorAll("[data-analytics-metric]").forEach((button) => {
    button.addEventListener("click", () => {
      analyticsActiveMetric = button.dataset.analyticsMetric;
      document.querySelectorAll("[data-analytics-metric]").forEach((item) => {
        item.setAttribute("aria-selected", item === button ? "true" : "false");
      });
      if (analyticsOverviewPayload) {
        renderAnalyticsTrend(el("analytics-trend-chart"), analyticsOverviewPayload.daily_series, analyticsActiveMetric);
        renderAnalyticsTrendSelection(analyticsSelectedTrendDate);
      }
    });
  });
  document.querySelectorAll("[data-analytics-monthly-metric]").forEach((button) => {
    button.addEventListener("click", () => {
      analyticsMonthlyMetric = button.dataset.analyticsMonthlyMetric;
      document.querySelectorAll("[data-analytics-monthly-metric]").forEach((item) => {
        item.setAttribute("aria-selected", item === button ? "true" : "false");
      });
      if (analyticsOverviewPayload) renderAnalyticsMonthlyTrend(analyticsOverviewPayload);
    });
  });
  if (el("analytics-trend-more")) {
    el("analytics-trend-more").addEventListener("click", () => {
      const panel = el("analytics-trend-details");
      const opening = panel.hidden;
      panel.hidden = !opening;
      el("analytics-trend-more").setAttribute("aria-expanded", opening ? "true" : "false");
      el("analytics-trend-more").firstChild.textContent = opening ? "收起区间对比 " : "查看区间对比 ";
      const arrow = el("analytics-trend-more").querySelector("span");
      if (arrow) arrow.textContent = opening ? "↑" : "→";
    });
  }
  if (el("analytics-customers-toggle")) {
    el("analytics-customers-toggle").addEventListener("click", () => {
      const panel = el("analytics-customers-details");
      const opening = panel.hidden;
      panel.hidden = !opening;
      el("analytics-customers-toggle").setAttribute("aria-expanded", opening ? "true" : "false");
      el("analytics-customers-toggle").firstChild.textContent = opening ? "收起重点客户名单 " : "查看重点客户名单 ";
      const arrow = el("analytics-customers-toggle").querySelector("span");
      if (arrow) arrow.textContent = opening ? "↑" : "→";
      if (opening) loadAnalyticsCustomers();
    });
  }
  const platformEntry = el("customer-platform-entry");
  if (platformEntry) platformEntry.addEventListener("click", () => loadCustomerPlatformAccounts());
  if (el("customer-platform-close")) el("customer-platform-close").addEventListener("click", closeCustomerPlatformAccounts);
  if (el("customer-platform-backdrop")) el("customer-platform-backdrop").addEventListener("click", closeCustomerPlatformAccounts);
  const lookupForm = el("customer-lookup-form");
  if (lookupForm) lookupForm.addEventListener("submit", (event) => {
    event.preventDefault();
    loadCustomerLookup();
  });
  if (el("customer-phone-lookup-open")) el("customer-phone-lookup-open").addEventListener("click", openCustomerLookup);
  ["customer-lookup-close", "customer-lookup-backdrop"].forEach((id) => {
    if (el(id)) el(id).addEventListener("click", closeCustomerLookup);
  });
  if (el("customer-lookup-input")) el("customer-lookup-input").addEventListener("input", (event) => {
    setCustomerLookupError("");
  });
  const moveCustomer = (direction) => {
    const items = analyticsCustomersPayload?.items || [];
    const next = PetrolAnalyticsUI.adjacentCustomerId(items, analyticsV2.selectedCustomerId, direction);
    if (next && next !== analyticsV2.selectedCustomerId) selectAnalyticsCustomer(next);
  };
  if (el("customer-mobile-back")) el("customer-mobile-back").addEventListener("click", () => {
    analyticsV2.mobileDetailOpen = false;
    updateCustomerDetailNavigation(analyticsCustomersPayload?.items || []);
  });
  const customerList = el("analytics-customer-list");
  if (customerList) customerList.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault(); moveCustomer(event.key === "ArrowUp" ? -1 : 1);
  });
  ["customer-operation-close", "customer-operation-cancel", "customer-operation-backdrop"].forEach((id) => {
    if (el(id)) el(id).addEventListener("click", closeCustomerOperationDialog);
  });
  if (el("customer-operation-form")) el("customer-operation-form").addEventListener("submit", saveCustomerOperation);
}

function closeCustomerOperationDialog() {
  if (el("customer-operation-dialog")) el("customer-operation-dialog").hidden = true;
  if (el("customer-operation-backdrop")) el("customer-operation-backdrop").hidden = true;
}

function openCustomerOperationDialog(action) {
  if (!analyticsV2.selectedCustomerId) {
    showToast("warning", "请先选择一位客户。");
    return;
  }
  const labels = { followup: "记录跟进", reminder: "设置提醒", postpone: "暂缓跟进" };
  const title = labels[action];
  if (!title) return;
  const dialog = el("customer-operation-dialog");
  dialog.dataset.action = action;
  el("customer-operation-title").textContent = title;
  el("customer-operation-customer").textContent = `客户：${analyticsV2.selectedCustomerId}`;
  el("customer-operation-note").value = "";
  el("customer-operation-reminder").value = "";
  el("customer-operation-note-label").firstChild.textContent = action === "postpone" ? "暂缓原因" : (action === "reminder" ? "提醒备注（可选）" : "跟进内容");
  el("customer-operation-reminder-label").hidden = action !== "reminder";
  el("customer-operation-submit").textContent = title;
  dialog.hidden = false;
  el("customer-operation-backdrop").hidden = false;
  (action === "reminder" ? el("customer-operation-reminder") : el("customer-operation-note")).focus();
}

async function saveCustomerOperation(event) {
  event.preventDefault();
  const dialog = el("customer-operation-dialog");
  const action = dialog.dataset.action || "";
  const button = el("customer-operation-submit");
  try {
    await withButtonLoading(button, () => fetchJson(`/api/analytics/customers/${encodeURIComponent(analyticsV2.selectedCustomerId)}/followups`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_type: action, note: el("customer-operation-note").value, reminder_at: el("customer-operation-reminder").value }),
    }));
    closeCustomerOperationDialog();
    showToast("success", `${{ followup: "跟进记录", reminder: "提醒", postpone: "暂缓状态" }[action]}已保存。`);
    await loadAnalyticsCustomerDetail(analyticsV2.selectedCustomerId);
    loadAnalyticsCustomers();
  } catch (error) {
    toastError("保存失败：", error);
  }
}

// ----- 客户卡片内联详情 -----
function analyticsDetailTarget(customerId) {
  if (analyticsCustomersPayload && (analyticsCustomersPayload.items || []).some((item) => String(item.customer_id) === String(customerId || ""))) return el("customer-detail-content");
  return Array.from(document.querySelectorAll("[data-analytics-customer-detail]"))
    .find((node) => node.dataset.analyticsCustomerDetail === String(customerId || "")) || el("customer-detail-content");
}

function renderAnalyticsDetailLoading(customerId) {
  const body = analyticsDetailTarget(customerId);
  if (!body) return;
  body.hidden = false;
  disposeCustomerDetailVue();
  body.textContent = "";
  body.append(analyticsNode("strong", "", "正在加载客户详情"), analyticsNode("p", "field-hint", "读取该客户的消费、偏好与标签依据。"));
}

function analyticsDetailRow(label, value) {
  const row = analyticsNode("div", "analytics-detail-row");
  row.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
  return row;
}

function maskCustomerPhone(value) {
  const text = String(value || "").trim();
  return /^\d{11}$/.test(text) ? `${text.slice(0, 3)}****${text.slice(-4)}` : text;
}

function customerActionButton(label, action, className) {
  const button = analyticsNode("button", className || "secondary-button", label);
  button.type = "button";
  button.dataset.customerOperation = action;
  return button;
}

function renderCustomerTrend(series) {
  const section = analyticsNode("section", "customer-detail-card customer-trend-card");
  const heading = analyticsNode("div", "customer-card-heading");
  heading.append(analyticsNode("h3", "", "消费趋势"), analyticsNode("span", "", "金额与到站次数拆分显示"));
  section.appendChild(heading);
  if (!series.length) {
    section.append(analyticsNode("p", "customer-compact-empty", "暂无逐日消费数据。"));
    return section;
  }
  if (series.length === 1) {
    const item = series[0];
    section.append(analyticsNode("p", "customer-single-consumption", `${item.business_date || "最近一次"} 到站 ${Number(item.order_count || 0)} 次，消费 ${money.format(Number(item.paid_amount || 0))} 元。当前仅有一次消费记录，不绘制趋势。`));
    return section;
  }
  const maxAmount = Math.max(...series.map((item) => Number(item.paid_amount || 0)), 1);
  const chart = analyticsNode("div", "customer-trend-chart");
  series.forEach((item) => {
    const column = analyticsNode("div", "customer-trend-column");
    const amount = analyticsNode("span", "customer-trend-amount", `${money.format(Number(item.paid_amount || 0))}元`);
    const bar = analyticsNode("span", "customer-trend-bar");
    bar.style.height = `${Math.max(6, Number(item.paid_amount || 0) / maxAmount * 74)}px`;
    const date = analyticsNode("span", "customer-trend-date", String(item.business_date || "").slice(5));
    column.append(amount, bar, date);
    chart.appendChild(column);
  });
  const visits = analyticsNode("div", "customer-visit-strip");
  visits.appendChild(analyticsNode("strong", "", "到站次数"));
  series.forEach((item) => visits.appendChild(analyticsNode("span", "", `${String(item.business_date || "").slice(5)} ${Number(item.order_count || 0)}次`)));
  section.append(chart, visits);
  return section;
}

function renderCustomerTrendVue(parent, series) {
  if (!window.PetrolCustomerTrend) return false;
  const items = Array.isArray(series) ? series : [];
  const maxAmount = Math.max(...items.map((item) => Number(item.paid_amount || 0)), 1);
  const model = {
    items: items.map((item) => ({
      date: String(item.business_date || "").slice(5),
      visits: Number(item.order_count || 0),
      amountText: money.format(Number(item.paid_amount || 0)),
      height: Math.max(6, Number(item.paid_amount || 0) / maxAmount * 74),
    })),
    singleSummary: "",
  };
  if (items.length === 1) {
    const item = items[0];
    model.singleSummary = `${item.business_date || "最近一次"} 到站 ${Number(item.order_count || 0)} 次，消费 ${money.format(Number(item.paid_amount || 0))} 元。当前仅有一次消费记录，不绘制趋势。`;
  }
  window.PetrolCustomerTrend.render(parent, model);
  return true;
}

function renderCustomerFollowups(items) {
  const section = analyticsNode("section", "customer-detail-card customer-followup-card");
  const heading = analyticsNode("div", "customer-card-heading");
  heading.append(analyticsNode("h3", "", "历史跟进"));
  section.appendChild(heading);
  const labels = { followup: "电话/到店跟进", reminder: "设置提醒", postpone: "暂缓跟进" };
  if (!items.length) {
    section.appendChild(analyticsNode("p", "customer-compact-empty", "暂无历史跟进记录。"));
    return section;
  }
  const timeline = analyticsNode("div", "customer-followup-timeline");
  items.forEach((item) => {
    const row = analyticsNode("article", "customer-followup-row");
    const meta = analyticsNode("div", "");
    meta.append(analyticsNode("strong", "", labels[item.action_type] || "跟进记录"), analyticsNode("time", "", item.created_at || "—"));
    const note = item.note || (item.reminder_at ? `提醒时间：${item.reminder_at.replace("T", " ")}` : "未填写补充说明");
    row.append(meta, analyticsNode("p", "", note));
    timeline.appendChild(row);
  });
  section.appendChild(timeline);
  return section;
}

function renderCustomerFollowupsVue(parent, items) {
  if (!window.PetrolCustomerFollowupHistory) return false;
  const labels = { followup: "电话/到店跟进", reminder: "设置提醒", postpone: "暂缓跟进" };
  const model = (Array.isArray(items) ? items : []).map((item, index) => ({
    key: `${item.created_at || ""}-${index}`,
    label: labels[item.action_type] || "跟进记录",
    createdAt: item.created_at || "—",
    note: item.note || (item.reminder_at ? `提醒时间：${String(item.reminder_at).replace("T", " ")}` : "未填写补充说明"),
  }));
  window.PetrolCustomerFollowupHistory.render(parent, model);
  return true;
}

function customerRecommendationReasons(detail) {
  const source = String(detail.action_reason || detail.rfm_reason || "").trim();
  if (!source) return ["当前数据不足，暂不能形成可靠推荐原因。"];
  return source.split(/[；;。\n]+/).map((item) => item.trim()).filter(Boolean).slice(0, 3);
}

function renderCustomerFollowupSummary(items) {
  const section = analyticsNode("section", "customer-followup-summary");
  section.appendChild(analyticsNode("strong", "", "最近跟进"));
  if (!items.length) {
    section.appendChild(analyticsNode("span", "", "暂无跟进记录，可使用上方操作开始记录。"));
    return section;
  }
  const latest = items[0];
  const labels = { followup: "跟进", reminder: "提醒", postpone: "暂缓" };
  const text = latest.note || (latest.reminder_at ? `提醒时间 ${String(latest.reminder_at).replace("T", " ")}` : "未填写补充说明");
  section.append(analyticsNode("span", "", `${labels[latest.action_type] || "跟进"} · ${latest.created_at || "时间未记录"}`), analyticsNode("p", "", text));
  return section;
}

function renderAnalyticsCustomerDetail(detail) {
  const body = analyticsDetailTarget(detail.customer_id);
  if (!body) return;
  body.hidden = false;
  disposeCustomerDetailVue();
  body.textContent = "";

  if (window.PetrolCustomerProfile) window.PetrolCustomerProfile.render(detail);
  else {
  const profile = analyticsNode("header", "customer-profile-header");
  const identity = analyticsNode("div", "customer-profile-identity");
  const titleRow = analyticsNode("div", "customer-profile-title");
  titleRow.append(analyticsNode("h2", "", detail.customer_id || "未命名客户"), analyticsNode("span", "analytics-segment-chip", detail.rfm_segment_label || "分群待判断"));
  const identityMeta = analyticsNode("p", "");
  identityMeta.append(
    analyticsNode("span", "", maskCustomerPhone(detail.phone) || "手机号未记录"),
    analyticsNode("span", "", detail.plate || "车牌未记录"),
    analyticsNode("span", "", detail.favorite_oil ? `常购 ${detail.favorite_oil}` : "油品偏好待判断"),
  );
  identity.append(titleRow, identityMeta, analyticsNode("small", "", `最近到站：${detail.last_business_date || "—"}`));
  const actions = analyticsNode("div", "customer-profile-actions");
  actions.append(customerActionButton("记录跟进", "followup", "primary-button"), customerActionButton("设置提醒", "reminder"), customerActionButton("暂缓跟进", "postpone"));
  profile.append(identity, actions);
  body.appendChild(profile);
  }

  if (window.PetrolCustomerRecommendation) window.PetrolCustomerRecommendation.render(detail);
  else {
  const conclusion = analyticsNode("section", "customer-recommendation-card");
  const result = analyticsNode("div", "customer-recommendation-result");
  result.append(analyticsNode("strong", "", "推荐结论"), analyticsNode("p", "customer-recommendation-sentence", detail.suggested_action || detail.action_label || "当前数据没有生成明确的行动建议。"));
  const reason = analyticsNode("div", "customer-recommendation-reason");
  const reasons = analyticsNode("ul", "customer-recommendation-list");
  customerRecommendationReasons(detail).forEach((item) => reasons.appendChild(analyticsNode("li", "", item)));
  reason.append(analyticsNode("strong", "", "推荐原因"), reasons);
  conclusion.append(result, reason);
  body.appendChild(conclusion);
  }

  const rfm = detail.rfm;
  if (window.PetrolCustomerRfm) {
    const intelligence = detail.customer_intelligence || {};
    window.PetrolCustomerRfm.render(rfm && rfm.code ? { available: true, items: [
      { key: "R", score: Number(rfm.r || 0), label: "最近消费", fact: `${Number(intelligence.recency_days || 0)} 天前` },
      { key: "F", score: Number(rfm.f || 0), label: "消费频率", fact: `${Number(detail.orders || 0)} 笔` },
      { key: "M", score: Number(rfm.m || 0), label: "消费金额", fact: `${money.format(Number(detail.fuel_paid_amount || 0))} 元` },
    ] } : { available: false });
  } else {
  if (rfm && rfm.code) {
    const rfmWrap = analyticsNode("section", "customer-detail-card customer-rfm-section");
    const rfmHeading = analyticsNode("div", "customer-card-heading");
    rfmHeading.append(analyticsNode("h3", "", "RFM 指标"), analyticsNode("span", "", "本站客户相对五档评分"));
    const rfmSection = analyticsNode("div", "analytics-detail-rfm-grid");
    [["R", rfm.r, "最近消费", `${Number((detail.customer_intelligence || {}).recency_days || 0)} 天前`], ["F", rfm.f, "消费频率", `${Number(detail.orders || 0)} 笔`], ["M", rfm.m, "消费金额", `${money.format(Number(detail.fuel_paid_amount || 0))} 元`]].forEach(([key, score, label, fact]) => {
      const card = analyticsNode("div", "analytics-detail-rfm-card");
      const scale = analyticsNode("span", "customer-rfm-scale");
      for (let point = 1; point <= 5; point += 1) scale.appendChild(analyticsNode("i", point <= Number(score || 0) ? "active" : ""));
      card.append(analyticsNode("strong", "", `${key}${score}`), analyticsNode("span", "", label), analyticsNode("b", "", `${score}/5`), scale, analyticsNode("small", "", fact));
      rfmSection.appendChild(card);
    });
    rfmWrap.append(rfmHeading, rfmSection);
    body.appendChild(rfmWrap);
  } else {
    const unavailable = analyticsNode("section", "customer-detail-card analytics-customer-empty empty-state");
    unavailable.append(analyticsNode("strong", "", "RFM 暂不可判断"), analyticsNode("span", "", "当前客户缺少足够的有效业务日数据。"));
    body.appendChild(unavailable);
  }
  }

  const followups = Array.isArray(detail.followups) ? detail.followups : [];
  if (window.PetrolCustomerFollowupSummary) window.PetrolCustomerFollowupSummary.render(followups);
  else body.appendChild(renderCustomerFollowupSummary(followups));

  const expanded = analyticsNode("details", "customer-expanded-details");
  expanded.appendChild(analyticsNode("summary", "", "查看完整消费与跟进详情"));
  const expandedBody = analyticsNode("div", "customer-expanded-content");
  const contactRows = [["手机号", detail.phone || "—"], ["加油卡号", detail.card || "—"], ["车牌号", detail.plate || "—"]].map(([label, value]) => ({ label, value }));
  const statsRows = [["首次消费", detail.first_business_date || "—"], ["最近消费", detail.last_business_date || "—"], ["累计订单", `${Number(detail.orders || 0)} 单`], ["累计实收", analyticsMetricText("fuel_paid_amount", detail.fuel_paid_amount)], ["累计升数", analyticsMetricText("volume_liters", detail.volume_liters)], ["平均客单", analyticsMetricText("average_ticket", detail.average_ticket)], ["常用支付", detail.favorite_payment || "—"]].map(([label, value]) => ({ label, value }));
  if (window.PetrolCustomerDetailData) window.PetrolCustomerDetailData.renderContacts(expandedBody, contactRows);
  else {
    const contacts = analyticsNode("section", "customer-detail-card customer-contact-card");
    const contactHeading = analyticsNode("div", "customer-card-heading");
    contactHeading.appendChild(analyticsNode("h3", "", "完整身份信息"));
    contacts.append(
      contactHeading,
      analyticsDetailRow("手机号", detail.phone || "—"),
      analyticsDetailRow("加油卡号", detail.card || "—"),
      analyticsDetailRow("车牌号", detail.plate || "—"),
    );
    expandedBody.appendChild(contacts);
  }
  const consumptionSeries = Array.isArray(detail.consumption_series) ? detail.consumption_series : [];
  if (!renderCustomerTrendVue(expandedBody, consumptionSeries)) expandedBody.appendChild(renderCustomerTrend(consumptionSeries));
  if (window.PetrolCustomerDetailData) window.PetrolCustomerDetailData.renderStats(expandedBody, statsRows, detail.rfm_reason || "R、F、M 为本站客户范围内的相对五档评分。");
  else {
    const statsSection = analyticsNode("section", "customer-detail-card customer-key-data");
    const statsHeading = analyticsNode("div", "customer-card-heading");
    statsHeading.appendChild(analyticsNode("h3", "", "关键数据"));
    const stats = analyticsNode("div", "customer-key-grid");
    statsRows.forEach((row) => stats.appendChild(analyticsDetailRow(row.label, row.value)));
    statsSection.append(statsHeading, stats);
    const scoreNote = analyticsNode("section", "customer-detail-card customer-score-note");
    scoreNote.append(analyticsNode("div", "customer-card-heading", ""), analyticsNode("p", "", detail.rfm_reason || "R、F、M 为本站客户范围内的相对五档评分。"));
    scoreNote.firstElementChild.appendChild(analyticsNode("h3", "", "评分说明"));
    expandedBody.append(statsSection, scoreNote);
  }
  if (!renderCustomerFollowupsVue(expandedBody, followups)) expandedBody.appendChild(renderCustomerFollowups(followups));
  expanded.appendChild(expandedBody);
  body.appendChild(expanded);
}

function loadAnalyticsCustomerDetail(customerId) {
  if (!customerId) return;
  renderAnalyticsDetailLoading(customerId);
  const detailPane = el("customer-detail-pane");
  if (detailPane) detailPane.scrollTop = 0;
  const scope = analyticsBeginScope("detail");
  const query = analyticsV2.cutoff ? `?cutoff=${encodeURIComponent(analyticsV2.cutoff)}` : "";
  return fetchJson(`/api/analytics/customers/${encodeURIComponent(customerId)}${query}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "detail", scope.token)) return;
      if (payload.customer_id !== analyticsV2.selectedCustomerId) return;
      PetrolAnalyticsUI.markCustomerViewed(analyticsV2, payload.customer_id);
      renderAnalyticsCustomerDetail(payload);
      if (analyticsCustomersPayload) renderAnalyticsCustomers(analyticsCustomersPayload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "detail", scope.token)) return;
      const body = analyticsDetailTarget(customerId);
      if (body) {
        disposeCustomerDetailVue();
        body.textContent = "";
        body.append(analyticsNode("strong", "", "客户详情加载失败"), analyticsNode("p", "field-hint", friendlyErrorMessage(error)));
      }
    });
}

function selectAnalyticsCustomer(customerId) {
  if (!customerId || customerId === analyticsV2.selectedCustomerId && analyticsV2.mobileDetailOpen) return;
  PetrolAnalyticsUI.selectCustomer(analyticsV2, customerId);
  if (analyticsCustomersPayload) renderAnalyticsCustomers(analyticsCustomersPayload);
  const selectedRow = Array.from(document.querySelectorAll("[data-analytics-customer-id]")).find((node) => node.dataset.analyticsCustomerId === String(customerId));
  if (selectedRow) selectedRow.scrollIntoView({ block: "nearest" });
  return loadAnalyticsCustomerDetail(customerId);
}

// 站点切换：中止在途请求并清空客户名单和详情。
function resetAnalyticsForStationSwitch() {
  analyticsAbortAll();
  PetrolAnalyticsUI.applyStationSwitch(analyticsV2);
  analyticsCustomersPayload = null;
  analyticsOverviewPayload = null;
  analyticsSelectedTrendDate = "";
  analyticsSelectedMonth = "";
  analyticsActiveMetric = "paid_amount";
  analyticsMonthlyMetric = "paid_amount";
  analyticsDashboardTab = "today";
  if (analyticsSearchTimer) {
    clearTimeout(analyticsSearchTimer);
    analyticsSearchTimer = null;
  }
  const search = el("customer-lookup-input");
  if (search) search.value = "";
  clearCustomerLookupRows();
  if (el("customer-lookup-panel")) el("customer-lookup-panel").hidden = true;
  if (el("customer-lookup-backdrop")) el("customer-lookup-backdrop").hidden = true;
  if (el("customer-platform-panel")) el("customer-platform-panel").hidden = true;
  if (el("customer-platform-backdrop")) el("customer-platform-backdrop").hidden = true;
  if (el("customer-platform-list")) el("customer-platform-list").textContent = "";
  closeCustomerOperationDialog();
  renderAnalyticsLoading();
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "站点已切换";
  renderAnalyticsCustomerListMessage("站点已切换", "客户名单已清空，正在读取新站点数据。");
}

async function loadOperationLogs() {
  const requestEpoch = ++operationLogRequestEpoch;
  try {
    const payload = await fetchJson("/api/logs");
    if (requestEpoch !== operationLogRequestEpoch) return;
    const logs = operationLogRows(payload);
    window.PetrolOperationLog.render(logs.map((row, index) => ({
      key: `${row.time || ""}-${index}`,
      title: operationLogTitle(row.action || row.title || "操作"),
      detail: operationLogDetail(row),
    })));
  } catch {
    // local log fallback
  }
}

function operationLogTitle(action) {
  const titles = {
    station_settings_saved: "修改站点业务配置",
    station_switched: "切换当前站点",
    station_directory_changed: "调整站点目录",
  };
  return titles[action] || action || "操作";
}

function auditFieldLabel(path) {
  if (path === "business_day_boundary") return "业务日切点";
  if (path.indexOf("payment_mapping.") === 0) return `支付渠道映射「${path.slice("payment_mapping.".length)}」`;
  if (path.indexOf("density.") === 0) return `油品密度 ${path.slice("density.".length)}`;
  if (path.indexOf("thresholds.") === 0) return `异常阈值 ${path.slice("thresholds.".length)}`;
  if (path.indexOf("gun_map.gun_no.") === 0) return `油枪 ${path.slice("gun_map.gun_no.".length)} 油品`;
  if (path.indexOf("tank_map.") === 0) return `油罐映射 ${path.slice("tank_map.".length)}`;
  return path;
}

function auditValueText(value) {
  if (value === null || value === undefined) return "（无）";
  if (value === true) return "已配置";
  if (value === false) return "未配置";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function operationLogDetail(row) {
  const detail = String(row.detail || row.time || "");
  let data;
  try {
    data = JSON.parse(detail);
  } catch {
    return detail;
  }
  if (!data || typeof data !== "object") return detail;
  if (data.schema === "station-switch-audit/v1") {
    return `当前站点：${data.from_station} → ${data.to_station}`;
  }
  if (data.schema === "station-directory-audit/v1") {
    const changes = [];
    if (data.added && data.added.length) changes.push(`新增：${data.added.join("、")}`);
    if (data.removed && data.removed.length) changes.push(`移除：${data.removed.join("、")}`);
    return changes.join("；") || detail;
  }
  if (data.schema === "station-settings-audit/v1") {
    const changes = Object.keys(data.changes || {}).sort().map((path) => {
      const change = data.changes[path] || {};
      return `${auditFieldLabel(path)}：${auditValueText(change.before)} → ${auditValueText(change.after)}`;
    });
    return `${data.station ? `站点 ${data.station}：` : ""}${changes.join("；")}` || detail;
  }
  return detail;
}

function shiftReportDeletionStatus(payload) {
  const invalidated = Number(payload.reports_invalidated || 0);
  const reportStatus = invalidated > 0
    ? `已生成的 ${invalidated} 个报表批次已一并清理；`
    : "该业务日没有已生成报表；";
  return `业务日已回到待上传班报状态；${reportStatus}重新上传班报或明确跳过后，可重新生成报表。`;
}

function deletionSuccessMessage(payload) {
  if (payload.kind === "shift_report") {
    return `已删除班报导入记录「${payload.filename}」。${shiftReportDeletionStatus(payload)}`;
  }
  const removed = payload.deleted_orders != null ? `，移除 ${payload.deleted_orders} 条订单` : "";
  const purged = Number(payload.reports_invalidated || 0);
  const reportNote = purged > 0 ? `；已生成的 ${purged} 个报表批次已一并清理，修正数据后可重新生成` : "";
  return `已删除订单导入记录「${payload.filename}」${removed}${reportNote}。`;
}

function confirmBatchDeletion(batch) {
  const counts = batch.order_counts || {};
  const flags = batch.day_flags || {};
  const days = batch.business_dates || [];
  if (batch.kind === "shift_report") {
    return window.confirm([
      `确定删除班报导入记录「${batch.filename}」？`,
      `业务日：${days.join("、") || "无"}`,
      "删除后该业务日回到待上传班报状态。若有已生成报表，将一并删除；重新上传班报或明确跳过后可重新生成。",
      "这里只删除导入记录和已生成报表，不会删除本机中留档的原始 Excel 文件。",
    ].join("\n"));
  }
  const flaggedDays = days.filter((day) => flags[day]?.has_shift || flags[day]?.has_reports);
  const lines = [
    `确定删除订单导入记录「${batch.filename}」？`,
    `覆盖业务日：${days.join("、") || "无"}`,
    `订单总数：${counts.total || 0}（油品 ${counts.fuel || 0} / 充值 ${counts.recharge || 0} / 便利店 ${counts.store || 0}）`,
  ];
  if (flaggedDays.length) {
    lines.push(`⚠ 警告：业务日 ${flaggedDays.join("、")} 已有交接班/报表数据，删除订单后已生成报表将一并删除，修正数据后需重新生成！`);
  }
  lines.push("这里只删除订单记录和已生成报表，不会删除本机中留档的原始 Excel 文件。");
  return window.confirm(lines.join("\n"));
}

function round2(value) {
  return Math.round((Number(value) + Number.EPSILON) * 100) / 100;
}

function setShiftFeedback(message, type = "info") {
  const target = el("shift-feedback");
  if (!target) return;
  target.className = `shift-feedback ${type}`;
  target.textContent = message || "";
}

function returnOilSupplementData() {
  return latestBusinessDayPayload?.supplements?.return_oil?.data || {};
}

function returnOilValue(oil) {
  const rows = Array.isArray(returnOilSupplementData().rows) ? returnOilSupplementData().rows : [];
  const row = rows.find((item) => item.oil === oil);
  return row && row.liters != null ? row.liters : "";
}

function renderShiftGunTable(report) {
  const rows = (report.guns || []).map((gun) => {
    const missed = num(gun.missed_volume);
    return `<tr${missed > 0 ? ' class="missed-row"' : ""}>
      <td>${gun.gun_no}</td>
      <td>${escapeAttribute(gun.oil)}</td>
      <td>${money.format(num(gun.price))}</td>
      <td>${money.format(num(gun.start_volume))}</td>
      <td>${money.format(num(gun.end_volume))}</td>
      <td>${money.format(num(gun.volume))}</td>
      <td>${missed > 0 ? money.format(missed) : "0"}</td>
    </tr>`;
  }).join("");
  const missedTotal = (report.guns || []).reduce((sum, gun) => sum + num(gun.missed_volume), 0);
  return `<table class="shift-gun-table">
    <thead><tr><th>枪号</th><th>油品</th><th>油价</th><th>起始字码</th><th>截止字码</th><th>走字</th><th>漏传油量</th></tr></thead>
    <tbody>${rows}</tbody>
    <tfoot><tr><td colspan="5">合计</td><td>${money.format(num(report.gun_total?.volume))}</td><td>${missedTotal ? money.format(round2(missedTotal)) : "0"}</td></tr></tfoot>
  </table>`;
}

function renderShiftOilTable(report) {
  const rows = (report.oils || []).map((row) => `<tr>
    <td>${escapeAttribute(row.oil)}</td>
    <td>${money.format(num(row.machine_price ?? row.price))}</td>
    <td>${money.format(num(row.volume))}</td>
    <td>${money.format(num(row.receivable_amount ?? row.receivable))}</td>
    <td>${money.format(num(row.paid_amount ?? row.received))}</td>
  </tr>`).join("");
  const total = report.oil_total || {};
  const totalRow = total.volume != null ? `<tfoot><tr><td>合计</td><td></td><td>${money.format(num(total.volume))}</td><td>${money.format(num(total.receivable_amount ?? total.receivable))}</td><td>${money.format(num(total.paid_amount ?? total.received))}</td></tr></tfoot>` : "";
  return `<table class="shift-oil-table">
    <thead><tr><th>油品</th><th>油机价</th><th>合计升数</th><th>应收</th><th>实收</th></tr></thead>
    <tbody>${rows}</tbody>
    ${totalRow}
  </table>`;
}

function renderShiftReportPanel() {
  const payload = latestBusinessDayPayload;
  const report = payload?.shift_report;
  if (!payload || !report) {
    window.PetrolShiftReportPanel.render({ empty: true });
    return;
  }
  const supplement = latestBusinessDayPayload?.supplements?.return_oil || null;
  const data = supplement?.data || {};
  const returnRows = Array.isArray(data.rows) ? data.rows : [];
  const hasReturned = returnRows.some((row) => num(row.liters) > 0);
  const returnedTotal = round2(returnRows.reduce((sum, row) => sum + num(row.liters), 0));
  const gross = num(report.meter_gross_volume ?? report.gun_total?.volume);
  const orderVolume = num(payload.summary?.total_volume_liters);
  const net = round2(gross - returnedTotal);
  const confirmed = payload.business_day_status === "confirmed";
  const confirmedBy = shiftConfirmedBy[payload.business_date] || "";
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
  window.PetrolShiftReportPanel.render(shiftPanelModel);
  renderReconciliation(payload.reconciliation || [], "shift-reconciliation-list");
}

async function confirmShiftReport(triggerButton) {
  if (!activeBusinessDate) return;
  const releaseAction = beginTodayWorkflowAction(triggerButton);
  if (!releaseAction) return;
  const businessDate = activeBusinessDate;
  const stationName = stationSettings?.active_station || "";
  const actionScope = todayHandoverScopeKey(businessDate, stationName);
  const actionStationEpoch = stationSwitchEpoch;
  const actionDayEpoch = dayRequestEpoch;
  const isCurrentScope = () => activeBusinessDate === businessDate
    && (stationSettings?.active_station || "") === stationName
    && stationSwitchEpoch === actionStationEpoch
    && dayRequestEpoch === actionDayEpoch
    && currentTodayHandoverScopeKey() === actionScope;
  try {
    var resolution = await requestTodayPriceDetailResolution(businessDate);
    if (resolution === "return") {
      await window.PetrolAppBridge.openTodayPriceDetail();
      return;
    }
    if (resolution === "stale" || !isCurrentScope()) return;
    const confirmedBy = el("shift-confirm-by")?.value.trim() || "";
    const result = await fetchJson(`/api/business-days/${encodeURIComponent(businessDate)}/confirm-shift-report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirmed_by: confirmedBy }),
      stationName,
    });
    // 请求已写入原站点/业务日；晚到响应不得改写新作用域的确认态或刷新日期。
    if (!isCurrentScope()) return;
    shiftConfirmedBy[businessDate] = result?.confirmed_by || confirmedBy;
    setMessage("success", `${businessDate} 班报已确认。`);
    showToast("success", `${businessDate} 班报已确认。`);
    logOperation("确认班报", confirmedBy ? `${businessDate}（确认人：${confirmedBy}）` : businessDate);
    viewedWorkflowStep = null;
    await loadDashboardDay(businessDate);
  } catch (error) {
    // 作用域切换后的旧请求失败不属于当前页面，不向新上下文弹出错误。
    if (isCurrentScope()) throw error;
  } finally {
    releaseAction();
  }
}

function bindEvents() {
  // 今日视图里的看板入口按钮始终是原生节点，两种模式都归这里绑定。
  document.querySelectorAll('[data-view="today"] [data-target-view]').forEach((button) => {
    button.addEventListener("click", (event) => {
      const target = event.currentTarget?.dataset?.targetView;
      if (target === "analytics" && event.currentTarget.closest('[data-view="today"]')) analyticsDashboardTab = "today";
      if (target) {
        closeGlobalNav();
        showView(target);
      }
    });
  });
  const shell = globalNav();
  // Vue 外壳负责抽屉与顶栏的渲染和事件；这里只注册业务回调。
  shell.onNavigate((view) => {
    closeGlobalNav();
    showView(view);
  });
  shell.onBusinessDayChange((value) => {
    selectPreviewBusinessDate(value);
  });
  shell.onStationChange((name) => switchActiveStation(name));
  document.addEventListener("click", async (event) => {
    // 注意：[data-target-view] 的导航点击由 bindEvents 顶部的逐按钮监听器处理（含关抽屉），
    // 这里不再重复处理，避免 showView 触发两次导致预览页重复加载。
    if (event.target.closest("#workflow-order-upload")) {
      openSmartImportPicker(el("workflow-order-upload"), "order");
    }
    if (event.target.closest("#top-new-business-day")) {
      openSmartImportPicker(el("top-new-business-day"), "order");
    }
    if (event.target.closest("#workflow-shift-upload")) {
      openSmartImportPicker(el("workflow-shift-upload"), "shift_report");
    }
    if (event.target.closest("#completed-upload-shift-report")) {
      openSmartImportPicker(el("completed-upload-shift-report"), "shift_report");
    }
    if (event.target.closest("#workflow-skip-shift-report")) {
      withButtonLoading(el("workflow-skip-shift-report"), skipShiftReport).catch(function handle(error) {
        toastError("设置仅订单数据出报失败：", error);
      });
    }
    if (event.target.closest("#workflow-open-supplements")) {
      showView("report-preview");
    }
    if (event.target.closest("#workflow-open-today-price-detail")) {
      await window.PetrolAppBridge.openTodayPriceDetail();
    }
    if (event.target.closest("#workflow-show-full-shift")) {
      var shiftDetail = el("workflow-shift-detail");
      if (shiftDetail) shiftDetail.hidden = false;
      window.dispatchEvent(new CustomEvent("petrol:today-handover-activate", { detail: { businessDate: activeBusinessDate, section: "guns" } }));
    }
    if (event.target.closest("#workflow-hide-full-shift")) {
      await window.PetrolAppBridge.closeTodayHandover();
    }
    if (event.target.closest("#workflow-confirm-result")) {
      confirmShiftReport(event.target.closest("#workflow-confirm-result")).catch(function handle(error) {
        toastError("确认失败：", error);
      });
    }
    if (event.target.closest("#workflow-acknowledge-difference") || event.target.closest("#workflow-review-complete")) {
      await advanceWorkflowView(event.target.closest("#workflow-acknowledge-difference, #workflow-review-complete"));
    }
    if (event.target.closest("#workflow-return-previous-step")) returnToPreviousWorkflowStep();
    if (event.target.closest("#workflow-continue-next-step")) await advanceWorkflowView(event.target.closest("#workflow-continue-next-step"));
    if (event.target.closest("#workflow-open-report-preview")) showView("report-preview");
    const completedReportDownload = event.target.closest("[data-report-download]");
    if (completedReportDownload) {
      triggerDownload(completedReportDownload.dataset.reportDownload, completedReportDownload.dataset.reportFilename)
        .catch((error) => toastError("报表下载失败：", error));
    }
    if (event.target.closest("#completed-regenerate")) {
      showView("report-preview");
    }
    if (event.target.closest("#return-to-workflow")) {
      viewedWorkflowStep = 1;
      renderTodayWorkspace(latestBusinessDayPayload);
    }
    if (event.target.closest("#workflow-return-to-completed")) {
      viewedWorkflowStep = null;
      renderTodayWorkspace(latestBusinessDayPayload);
    }
    const historyDay = event.target.closest("[data-history-date]");
    if (historyDay) {
      openHistoricalBusinessDay(historyDay.dataset.historyDate).catch(function handle(error) {
        toastError("历史业务日加载失败：", error);
      });
    }
    const historySection = event.target.closest("[data-history-section]");
    if (historySection && historicalBusinessDayPayload) {
      if (historySection.dataset.historySection !== "corrections" && !el("history-correction-tools")?.hidden
          && window.PetrolSupplementEditor?.guardNavigation
          && !(await window.PetrolSupplementEditor.guardNavigation())) return;
      renderHistorySection(historySection.dataset.historySection, historicalBusinessDayPayload);
    }
    if (event.target.closest("#history-back")) {
      if (window.PetrolSupplementEditor?.guardNavigation
          && !(await window.PetrolSupplementEditor.guardNavigation())) return;
      historyDetailRequestToken += 1;
      historicalBusinessDayPayload = null;
      el("history-day-detail").hidden = true;
      if (window.PetrolHistoryPage) window.PetrolHistoryPage.showList();
      el("history-correction-tools").hidden = true;
    }
    const historyDeleteSource = event.target.closest("[data-history-delete-source]");
    if (historyDeleteSource) {
      deleteHistoricalSourceBatch(historyDeleteSource.dataset.historyDeleteSource).catch(function handle(error) {
        toastError("删除失败：", error);
      });
    }
    if (event.target.closest("#shift-upload-trigger")) openSmartImportPicker(el("shift-upload-trigger"), "shift_report");
    if (event.target.closest("#workflow-upload-shift-report")) openSmartImportPicker(el("workflow-upload-shift-report"), "shift_report");
    if (event.target.closest("#add-station")) addStation().catch((error) => setStationManageStatus(`新增站点失败：${error.message}`));
    const deleteStationButton = event.target.closest("[data-delete-station]");
    if (deleteStationButton) deleteStation(deleteStationButton.dataset.deleteStation);
    // 补录保存按钮由 Vue 编辑器自身处理（含禁用与错误提示），app.js 不再介入。
    if (event.target.closest("#save-station-settings")) {
      withButtonLoading(el("save-station-settings"), saveStationSettings).catch((error) => {
        const status = el("station-settings-status");
        if (status) status.textContent = `保存配置失败：${error.message}`;
        toastError("保存配置失败：", error);
      });
    }
    if (event.target.closest("#discard-station-settings")) {
      discardStationSettings().catch((error) => {
        const status = el("station-settings-status");
        if (status) status.textContent = `放弃修改失败：${friendlyErrorMessage(error)}`;
        toastError("放弃修改失败：", error);
      });
    }
    if (event.target.closest("#rebuild-order-business-days")) openRebuildBusinessDaysDialog();
    if (event.target.closest("#rebuild-business-days-cancel") || event.target.closest("#rebuild-business-days-close") || event.target.closest("#rebuild-business-days-backdrop")) closeRebuildBusinessDaysDialog();
    if (event.target.closest("#rebuild-business-days-confirm")) rebuildOrderBusinessDays();
    if (event.target.closest("#open-data-dir")) {
      openDataDir().catch((error) => {
        const status = el("data-dir-status");
        if (status) status.textContent = `打开数据目录失败：${error.message}`;
        toastError("打开数据目录失败：", error);
      });
    }
    if (event.target.closest("#create-full-backup")) {
      createFullBackup().catch((error) => {
        const status = el("data-dir-status");
        if (status) status.textContent = `创建完整恢复点失败：${friendlyErrorMessage(error)}`;
        toastError("创建完整恢复点失败：", error);
      });
    }
    if (event.target.closest("#add-settings-gun") && stationSettings) {
      stationSettings.gun_map = [...(stationSettings.gun_map || []), { gun_no: "", oil: "92#" }];
      settingsMapRows("gun", stationSettings.gun_map);
      markStationSettingsDirty();
    }
    if (event.target.closest("#add-settings-tank") && stationSettings) {
      stationSettings.tank_map = [...(stationSettings.tank_map || []), { tank_no: "", oil: "92#" }];
      settingsMapRows("tank", stationSettings.tank_map);
      markStationSettingsDirty();
    }
    const removeSettingsMap = event.target.closest("[data-remove-settings-map]");
    if (removeSettingsMap && stationSettings) {
      const key = removeSettingsMap.dataset.removeSettingsMap === "gun" ? "gun_map" : "tank_map";
      stationSettings[key].splice(Number(removeSettingsMap.dataset.settingsIndex), 1);
      settingsMapRows(removeSettingsMap.dataset.removeSettingsMap, stationSettings[key]);
      markStationSettingsDirty();
    }
    // 快报明细行的增删改与保存全部由 Vue 补录编辑器管理。
    const analyticsBusinessDay = event.target.closest("[data-analytics-business-date]");
    if (analyticsBusinessDay) {
      const businessDate = analyticsBusinessDay.dataset.analyticsBusinessDate;
      selectPreviewBusinessDate(businessDate)
        .then((changed) => { if (changed) showView("today"); })
        .catch((error) => toastError("业务日打开失败：", error));
    }
    const analyticsTrendDay = event.target.closest("[data-analytics-trend-date]");
    if (analyticsTrendDay) {
      analyticsSelectedTrendDate = analyticsTrendDay.dataset.analyticsTrendDate || "";
      if (analyticsOverviewPayload) renderAnalyticsTrend(el("analytics-trend-chart"), analyticsOverviewPayload.daily_series, analyticsActiveMetric);
      renderAnalyticsTrendSelection(analyticsSelectedTrendDate);
    }
    const analyticsMonth = event.target.closest("[data-analytics-month]");
    if (analyticsMonth && !analyticsMonth.disabled) {
      analyticsSelectedMonth = analyticsMonth.dataset.analyticsMonth || "";
      if (analyticsOverviewPayload) renderAnalyticsMonthlyTrend(analyticsOverviewPayload);
    }
    const customerActionTab = event.target.closest("[data-customer-action]");
    if (customerActionTab) {
      PetrolAnalyticsUI.setAction(analyticsV2, customerActionTab.dataset.customerAction);
      const intelligence = analyticsOverviewPayload?.customer_intelligence || {};
      renderCustomerActionTabs({ ...(intelligence.action_summary || {}), __total: Number(intelligence.model?.personal_customer_count || 0) });
      loadAnalyticsCustomers();
    }
    const customerOperation = event.target.closest("[data-customer-operation]");
    if (customerOperation) openCustomerOperationDialog(customerOperation.dataset.customerOperation);
    const analyticsCustomer = event.target.closest("[data-analytics-customer-id]");
    if (analyticsCustomer) selectAnalyticsCustomer(analyticsCustomer.dataset.analyticsCustomerId);
    const analyticsRetry = event.target.closest("[data-analytics-retry]");
    if (analyticsRetry) {
      if (analyticsRetry.dataset.analyticsRetry === "customers") loadAnalyticsCustomers();
      else loadAnalyticsDashboard();
    }
    if (event.target.closest("#smart-import-close") || event.target.closest("#smart-import-cancel") || event.target.closest("#smart-import-backdrop")) cancelSmartImportPreview();
    if (event.target.closest("#smart-import-confirm")) commitSmartImportPreview().catch((error) => {
      const status = el("smart-import-status");
      if (status) status.textContent = `导入未完成：${friendlyErrorMessage(error)}`;
      toastError("智能导入失败：", error);
    });
    if (event.target.closest("#confirm-shift-report")) {
      const button = el("confirm-shift-report");
      withButtonLoading(button, () => confirmShiftReport(button)).catch((error) => {
        setShiftFeedback(`班报确认失败：${error.message}`, "error");
        toastError("班报确认失败：", error);
      });
    }
  });
  document.addEventListener("input", (event) => {
    if (event.target.matches("[data-settings-map]") && stationSettings) {
      const key = event.target.dataset.settingsMap === "gun" ? "gun_map" : "tank_map";
      const row = stationSettings[key]?.[Number(event.target.dataset.settingsIndex)];
      if (row) row[event.target.dataset.settingsField] = event.target.value;
      markStationSettingsDirty();
    }
    if (event.target.matches("#business-day-boundary, #density-92, #density-95, #density-0, #tank-difference-threshold, #settings-payment-mapping")) markStationSettingsDirty();
  });
  const smartImportOrderFiles = el("smart-import-order-files");
  if (smartImportOrderFiles) smartImportOrderFiles.addEventListener("change", (event) => {
    previewSmartImportFiles(event.target.files, "order").catch((error) => {
      setMessage("error", `文件识别失败：${friendlyErrorMessage(error)}`);
      toastError("文件识别失败：", error);
    });
    event.target.value = "";
  });
  const smartImportShiftFiles = el("smart-import-shift-files");
  if (smartImportShiftFiles) smartImportShiftFiles.addEventListener("change", (event) => {
    previewSmartImportFiles(event.target.files, "shift_report").catch((error) => {
      setMessage("error", `文件识别失败：${friendlyErrorMessage(error)}`);
      toastError("文件识别失败：", error);
    });
    event.target.value = "";
  });
  const smartImportPreviewList = el("smart-import-preview-list");
  if (smartImportPreviewList) smartImportPreviewList.addEventListener("change", updateSmartImportConfirmState);
  window.addEventListener("petrol:smart-import-selection-changed", updateSmartImportConfirmState);
  const smartImportMismatch = el("smart-import-mismatch");
  if (smartImportMismatch) smartImportMismatch.addEventListener("change", updateSmartImportConfirmState);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && el("global-nav-drawer") && !el("global-nav-drawer").hidden) {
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
      if (event.key === "Escape" && !rebuildBusinessDaysBusy) {
        event.preventDefault();
        closeRebuildBusinessDaysDialog();
      }
      return;
    }
    if (el("customer-platform-panel") && !el("customer-platform-panel").hidden && event.key === "Escape") {
      event.preventDefault(); closeCustomerPlatformAccounts(); return;
    }
    if (el("customer-lookup-panel") && !el("customer-lookup-panel").hidden && event.key === "Escape") {
      event.preventDefault(); closeCustomerLookup(); return;
    }
    if (el("customer-operation-dialog") && !el("customer-operation-dialog").hidden && event.key === "Escape") {
      event.preventDefault(); closeCustomerOperationDialog(); return;
    }
  });
  window.addEventListener("pagehide", () => {
    if (smartImportHasPreview() && !smartImportIsCommitted() && !smartImportIsCommitting()) cancelSmartImportPreview();
  });
  // 补录日期 change 与保存按钮均由 Vue 补录编辑器内部处理。
  document.addEventListener("change", (event) => {
    if (event.target.matches("#business-day-boundary, #density-92, #density-95, #density-0, #tank-difference-threshold, #settings-payment-mapping, [data-settings-map]")) markStationSettingsDirty();
  });
}

bindEvents();
renderShiftReportPanel();
// 补录编辑器保存成功后的联动：刷新主业务日（汇总/工作流步骤可能随补录变化）。
if (window.PetrolSupplementEditor && typeof window.PetrolSupplementEditor.setOnSaved === "function") {
  window.PetrolSupplementEditor.setOnSaved((date) => {
    if (date && date === activeBusinessDate) return loadDashboardDay(date);
    return Promise.resolve();
  });
}
updateClock();
setInterval(updateClock, 1000);
checkHealth();
loadStationSettings().then((ready) => {
  if (!ready) {
    showToast("error", "站点配置读取失败，请刷新页面重试。业务数据尚未加载。");
    return;
  }
  loadCurrentDashboard();
  loadOperationLogs();
  refreshHubBadges();
});
