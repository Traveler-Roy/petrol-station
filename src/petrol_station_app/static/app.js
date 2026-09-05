let uploadId = null;
let activeBusinessDate = null;
let latestSummary = null;
let latestBusinessDayPayload = null;
let activeChartDetail = "oil";
let activeSegment = { type: null, index: null };
let chartDetailTrigger = null;
let activeTrendSeries = "volume";
let priceDetailRows = [];
let shiftDraftTimer = null;
let stationSettings = null;
let shiftConfirmedBy = {};
let smartImportPreview = null;
let smartImportLastTrigger = null;
let smartImportCommitted = false;
let smartImportCommitting = false;
let smartImportMode = "order";
let stationSettingsDirty = false;
let stationSettingsSaving = false;
let rebuildBusinessDaysLastFocus = null;
let rebuildBusinessDaysBusy = false;
let rebuildBusinessDaysCompleted = false;
let forcedWorkflowStep = null;
let historicalBusinessDayPayload = null;
let historyDetailRequestToken = 0;

const money = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
const palette = ["#1677e8", "#10a7a0", "#23c782", "#f5bd18", "#ff8a18", "#e43d2f", "#7b61ff", "#6f7d78"];
const SEGMENT_OVERLAP_DEGREES = 0.35;
const validViews = new Set([...document.querySelectorAll("[data-view]")].map((node) => node.dataset.view));
const defaultTankRows = [
  { tank_no: 1, oil: "0#" },
  { tank_no: 2, oil: "92#" },
  { tank_no: 3, oil: "0#" },
  { tank_no: 4, oil: "95#" },
];
let tankRecords = defaultTankRows.map((row) => ({
  ...row,
  opening_total_height: "",
  opening_water_height: "",
  opening_liters: "",
  incoming_liters: "",
  transfer_liters: "",
  closing_total_height: "",
  closing_liters: "",
}));

function el(id) {
  return document.getElementById(id);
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

function nullableNumber(value) {
  if (value === "" || value === null || value === undefined) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function openGlobalNav() {
  const drawer = el("global-nav-drawer");
  const backdrop = el("global-nav-backdrop");
  if (drawer) drawer.hidden = false;
  if (backdrop) backdrop.hidden = false;
}

function closeGlobalNav() {
  const drawer = el("global-nav-drawer");
  const backdrop = el("global-nav-backdrop");
  if (drawer) drawer.hidden = true;
  if (backdrop) backdrop.hidden = true;
}

const previewDraftGuards = new Set();
let draftNavigationPending = false;
async function guardPreviewNavigation() {
  if (draftNavigationPending) return false;
  draftNavigationPending = true;
  try {
    for (const guard of previewDraftGuards) if (!(await guard())) return false;
    return true;
  } finally { draftNavigationPending = false; }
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
  if (!(await guardPreviewNavigation())) {
    if (el("business-day-select")) el("business-day-select").value = activeBusinessDate || "";
    return false;
  }
  try {
    await loadDashboardDay(businessDate);
    window.dispatchEvent(new CustomEvent("petrol:business-day-changed", { detail: { businessDate } }));
    return true;
  } catch (error) { toastError("业务日切换失败：", error); return false; }
}
async function showView(view, updateUrl) {
  if (!(await guardPreviewNavigation())) return false;
  var targetView = validViews.has(view) ? view : "today";
  document.querySelectorAll(".view-panel").forEach(function toggle(panel) {
    panel.classList.toggle("active", panel.dataset.view === targetView);
  });
  document.querySelectorAll("[data-target-view]").forEach(function toggle(button) {
    button.classList.toggle("active", button.dataset.targetView === targetView);
  });
  document.querySelector(".app-shell")?.classList.toggle("report-preview-mode", targetView === "report-preview");
  if (updateUrl !== false) history.replaceState(null, "", "#" + targetView);
  if (targetView === "history" && typeof loadBusinessDayHistory === "function") loadBusinessDayHistory();
  if (targetView === "settings") loadStationSettings();
  if (targetView === "imports") loadImportBatches();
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
  getStationName: () => stationSettings?.active_station || el("station-select")?.value || el("topbar-station-name")?.textContent || "",
  openNav: openGlobalNav,
  registerDraftGuard: (guard) => { previewDraftGuards.add(guard); return () => previewDraftGuards.delete(guard); },
  askUnsaved: askUnsavedPreview,
  selectBusinessDate: selectPreviewBusinessDate,
  showView,
};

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
    const history = await fetchJson("/api/reports/history");
    updateHubBadge("report-management", reportHistoryRows(history).length);
  } catch {
    // 徽标拉取失败保持隐藏
  }
  try {
    const imports = await fetchJson("/api/imports");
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

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const payload = await response.json();
      message = payload.detail || message;
    } catch {
      // keep HTTP message
    }
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

async function checkHealth() {
  try {
    await fetchJson("/api/health");
    if (el("health-text")) el("health-text").textContent = "本地数据 · 正常";
  } catch {
    if (el("health-text")) el("health-text").textContent = "本地数据 · 未连接";
  }
}

function appendSmartImportText(parent, tagName, text, className) {
  const node = document.createElement(tagName);
  if (className) node.className = className;
  node.textContent = text || "";
  parent.appendChild(node);
  return node;
}

function smartImportIsOpen() {
  const dialog = el("smart-import-dialog");
  return Boolean(smartImportPreview && dialog && !dialog.hidden);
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
    if (confirm) confirm.disabled = !smartImportPreview;
    if (smartImportPreview) updateSmartImportConfirmState();
  } else if (dialog) {
    dialog.focus();
  }
}

function openSmartImportPicker(trigger, mode) {
  if (smartImportCommitting) return;
  smartImportMode = mode === "shift_report" ? "shift_report" : "order";
  smartImportLastTrigger = trigger || document.activeElement;
  const picker = el(smartImportMode === "shift_report" ? "smart-import-shift-files" : "smart-import-order-files");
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
  if (smartImportCommitting) {
    const status = el("smart-import-status");
    if (status) status.textContent = "正在保存导入数据，请稍候…";
    return false;
  }
  const previewId = smartImportPreview ? smartImportPreview.preview_id : null;
  smartImportPreview = null;
  smartImportCommitted = false;
  setSmartImportDialogOpen(false);
  if (previewId) {
    try {
      await fetch(`/api/smart-import/previews/${encodeURIComponent(previewId)}`, { method: "DELETE", keepalive: true });
    } catch {
      // 取消清理由服务端的两小时回收兜底；不能阻止用户关闭对话框。
    }
  }
  if (smartImportLastTrigger && typeof smartImportLastTrigger.focus === "function") smartImportLastTrigger.focus();
  return true;
}

function selectedSmartImportRows() {
  return Array.from(document.querySelectorAll("[data-smart-import-file-id]")).filter((row) => {
    const checkbox = row.querySelector(".smart-import-selection");
    return checkbox && checkbox.checked;
  });
}

function smartImportSelectionMismatchReason() {
  const rows = selectedSmartImportRows();
  const expectedMismatch = rows.find((row) => row.dataset.smartImportBusinessDateMismatch === "true");
  if (expectedMismatch) {
    const expected = expectedMismatch.dataset.smartImportExpectedDate || "当前业务日";
    const actual = expectedMismatch.dataset.smartImportDates || "班报实际业务日";
    return `当前业务日为 ${expected}；所选班报属于 ${actual}，确认后将导入班报实际业务日。`;
  }
  const kinds = rows.map((row) => row.dataset.smartImportKind);
  if (!kinds.includes("order") || !kinds.includes("shift_report")) return "";
  const dates = [];
  rows.forEach((row) => {
    (row.dataset.smartImportDates || "").split(",").forEach((date) => {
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
  const missingOrderDate = selectedSmartImportRows().some((row) => {
    const selector = row.querySelector(".smart-import-order-date");
    return selector && !selector.value;
  });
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
  confirm.disabled = !hasSelection || missingOrderDate || (requiresAcknowledgement && !acknowledgement.checked);
}

function duplicateSmartImportRecoveryDates(payload, mode) {
  const files = Array.isArray(payload && payload.files) ? payload.files : [];
  if (!files.length || !files.every((item) => item && item.kind === "duplicate")) return [];
  const expectedKind = mode === "shift_report" ? "shift_report" : "order";
  if (!files.every((item) => (item.original_kind || item.report_type) === expectedKind)) return [];
  const dates = files.reduce((allDates, item) => allDates.concat(item.business_dates || []), []);
  return [...new Set(dates)].sort();
}

function renderSmartImportPreview(payload) {
  const target = el("smart-import-preview-list");
  const status = el("smart-import-status");
  const result = el("smart-import-result");
  if (!target || !status || !result) return;
  target.textContent = "";
  result.textContent = "";
  status.textContent = `已识别 ${payload.files.length} 个文件，请确认后导入。系统先按当前业务日边界 ${payload.boundary || "08:00"} 生成候选日期，再将整张订单表归入订单数最多的业务日；不使用文件名。`;
  (payload.files || []).forEach((item) => {
    const row = document.createElement("article");
    row.className = `smart-import-file-row ${item.status || ""}`;
    row.dataset.smartImportFileId = item.id;
    row.dataset.smartImportKind = item.kind || "unknown";
    row.dataset.smartImportOriginalKind = item.original_kind || item.kind || "unknown";
    row.dataset.smartImportDates = (item.business_dates || []).join(",");
    row.dataset.smartImportExpectedDate = item.expected_business_date || "";
    row.dataset.smartImportBusinessDateMismatch = item.business_date_mismatch ? "true" : "false";
    const pick = document.createElement("input");
    pick.className = "smart-import-selection";
    pick.type = "checkbox";
    const effectiveKind = item.kind === "duplicate" ? item.original_kind : item.kind;
    const isCurrentMode = effectiveKind === smartImportMode;
    const wrongEntry = !isCurrentMode && (effectiveKind === "order" || effectiveKind === "shift_report");
    const hiddenReference = item.kind === "reference";
    pick.checked = Boolean(isCurrentMode && (item.status === "ready" || (item.kind === "order" && item.status === "needs_business_date")));
    pick.disabled = item.status === "skipped" || !isCurrentMode;
    pick.setAttribute("aria-label", `选择 ${item.filename || "文件"}`);
    row.appendChild(pick);
    const content = document.createElement("div");
    content.className = "smart-import-file-content";
    appendSmartImportText(content, "strong", item.filename || "未命名文件");
    const kindNames = { order: "订单明细", shift_report: "综合班报", duplicate: "重复文件", unknown: "无法识别" };
    appendSmartImportText(content, "span", `${kindNames[item.kind] || "不支持的文件"} · ${(item.business_dates || []).join("、") || "未识别业务日"}`, "smart-import-file-meta");
    (item.messages || []).forEach((message) => appendSmartImportText(content, "small", message, "smart-import-file-message"));
    if (isCurrentMode && item.kind === "order" && item.status === "needs_business_date") {
      const dateField = document.createElement("label");
      dateField.className = "smart-import-reference-date";
      appendSmartImportText(dateField, "span", "整张表归入");
      const dateSelect = document.createElement("select");
      dateSelect.className = "smart-import-order-date";
      const placeholder = document.createElement("option");
      placeholder.value = "";
      placeholder.textContent = "请选择业务日";
      dateSelect.appendChild(placeholder);
      (item.business_dates || []).forEach((date) => {
        const option = document.createElement("option");
        const count = item.business_date_counts && item.business_date_counts[date];
        option.value = date;
        option.textContent = count == null ? date : `${date}（${count} 条候选记录）`;
        dateSelect.appendChild(option);
      });
      dateSelect.addEventListener("change", () => {
        row.dataset.smartImportDates = dateSelect.value;
        updateSmartImportConfirmState();
      });
      dateField.appendChild(dateSelect);
      content.appendChild(dateField);
      row.classList.add("needs-attention");
    }
    if (wrongEntry) {
      const wrongEntryMessage = effectiveKind === "order"
        ? "该文件是订单明细，请使用“上传订单明细”入口。"
        : "该文件是综合班报，请使用“上传综合班报”入口。";
      appendSmartImportText(content, "small", wrongEntryMessage, "smart-import-file-message");
    }
    if (hiddenReference) appendSmartImportText(content, "small", "该文件不属于日常导入内容，已跳过。", "smart-import-file-message");
    row.appendChild(content);
    const state = appendSmartImportText(row, "span", item.status === "skipped" || !isCurrentMode ? "将跳过" : "待导入", `smart-import-state ${item.status || ""}`);
    state.setAttribute("aria-label", state.textContent);
    target.appendChild(row);
  });
  updateSmartImportConfirmState();
}

async function previewSmartImportFiles(files, mode) {
  const list = Array.from(files || []);
  if (!list.length) return;
  if (smartImportCommitting) return;
  smartImportMode = mode === "shift_report" ? "shift_report" : "order";
  if (smartImportPreview) await cancelSmartImportPreview();
  const form = new FormData();
  list.forEach((file) => form.append("files", file));
  const stationSelect = el("station-select");
  const station = stationSelect ? stationSelect.value : "";
  if (station) form.append("station", station);
  if (smartImportMode === "shift_report" && activeBusinessDate) form.append("expected_business_date", activeBusinessDate);
  setMessage("loading", "正在上传并识别所选 Excel 文件...");
  const status = el("smart-import-status");
  const previewList = el("smart-import-preview-list");
  if (status) status.textContent = `正在上传并识别 ${list.length} 个文件，请稍候…`;
  if (previewList) previewList.textContent = "";
  setSmartImportDialogOpen(true);
  const payload = await fetchJson("/api/smart-import/preview", { method: "POST", body: form });
  smartImportPreview = payload;
  smartImportCommitted = false;
  const duplicateDates = duplicateSmartImportRecoveryDates(payload, smartImportMode);
  if (duplicateDates.length) {
    const date = duplicateDates[duplicateDates.length - 1];
    const label = smartImportMode === "shift_report" ? "综合班报" : "订单明细";
    const message = `${label}均已导入，本次已跳过 ${payload.files.length} 个重复文件；已有业务日：${duplicateDates.join("、")}。`;
    setMessage("info", message);
    showToast("info", message);
    await cancelSmartImportPreview();
    forcedWorkflowStep = null;
    const refreshed = await refreshSmartImportAfterCommit(duplicateDates);
    if (!refreshed) setMessage("warning", "重复文件已跳过，但页面刷新失败，请手动刷新。");
    return;
  }
  renderSmartImportPreview(payload);
  setSmartImportDialogOpen(true);
}

function smartImportSelections() {
  return Array.from(document.querySelectorAll("[data-smart-import-file-id]")).map((row) => {
    const fileId = row.dataset.smartImportFileId;
    const checkbox = row.querySelector(".smart-import-selection");
    const orderDate = row.querySelector(".smart-import-order-date");
    return {
      file_id: fileId,
      selected: Boolean(checkbox && checkbox.checked),
      order_business_date: orderDate ? orderDate.value : null,
    };
  });
}

function updateSmartImportPreviewResults(payload) {
  (payload.files || []).forEach((item) => {
    const row = document.querySelector(`[data-smart-import-file-id="${item.id}"]`);
    if (!row) return;
    const state = row.querySelector(".smart-import-state");
    const checkbox = row.querySelector(".smart-import-selection");
    row.classList.remove("ready", "needs_business_date", "needs-attention");
    row.classList.add(item.status === "imported" ? "imported" : "skipped");
    if (checkbox) {
      checkbox.checked = item.status === "imported";
      checkbox.disabled = true;
    }
    if (state) {
      state.textContent = item.status === "imported" ? "已导入" : "已跳过";
      state.className = `smart-import-state ${item.status === "imported" ? "imported" : "skipped"}`;
      state.setAttribute("aria-label", state.textContent);
    }
    const content = row.querySelector(".smart-import-file-content");
    (item.messages || []).forEach((message) => {
      if (content) appendSmartImportText(content, "small", message, "smart-import-file-message");
    });
  });
}

function renderSmartImportResults(payload) {
  const target = el("smart-import-result");
  if (!target) return;
  target.textContent = "";
  (payload.files || []).forEach((item) => {
    const row = document.createElement("p");
    row.className = item.status === "imported" ? "smart-import-result-success" : "smart-import-result-skip";
    const message = (item.messages || []).join("；");
    row.textContent = `${item.filename || "文件"}：${item.status === "imported" ? "已导入" : "已跳过"}${message ? `（${message}）` : ""}`;
    target.appendChild(row);
  });
  if (payload.waiting_for_order) appendSmartImportText(target, "p", `班报已保存，等待同日订单后自动对账：${(payload.waiting_for_order_dates || []).join("、")}。`, "smart-import-result-waiting");
}

function closeSmartImportAfterSuccessfulImport() {
  window.setTimeout(function closeAfterSuccess() {
    if (smartImportCommitted) {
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
    const refreshes = await Promise.allSettled([loadImportBatches(), refreshHubBadges()]);
    return refreshes.every((result) => result.status === "fulfilled");
  } catch {
    return false;
  }
}

async function commitSmartImportPreview() {
  if (!smartImportPreview || smartImportCommitting) return;
  let smartImportCommittedSuccessfully = false;
  smartImportCommitting = true;
  setSmartImportCommittingState(true);
  const button = el("smart-import-confirm");
  try {
    const payload = await withButtonLoading(button, () => fetchJson("/api/smart-import/commit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preview_id: smartImportPreview.preview_id,
        selections: smartImportSelections(),
        confirm_date_mismatch: Boolean(el("smart-import-mismatch") && el("smart-import-mismatch").checked),
        confirm_expected_date_mismatch: Boolean(el("smart-import-mismatch") && el("smart-import-mismatch").checked),
      }),
    }));
    updateSmartImportPreviewResults(payload);
    renderSmartImportResults(payload);
    smartImportCommitted = true;
    smartImportPreview = null;
    forcedWorkflowStep = null;
    const orderDates = payload.order_business_dates || [];
    smartImportCommittedSuccessfully = Number(payload.imported_count || 0) > 0;
    const refreshed = await refreshSmartImportAfterCommit(payload.business_dates || orderDates);
    const completedMessage = payload.waiting_for_order ? "班报已保存，等待同日订单后自动对账。" : `已导入 ${payload.imported_count || 0} 个文件，跳过 ${payload.skipped_count || 0} 个文件。`;
    const message = refreshed ? completedMessage : "数据已导入，页面刷新失败，请手动刷新。";
    const messageType = refreshed && payload.imported_count ? "success" : "warning";
    setMessage(messageType, message);
    showToast(messageType, message);
    logOperation("智能导入", message);
  } finally {
    smartImportCommitting = false;
    setSmartImportCommittingState(false);
    if (smartImportCommittedSuccessfully) closeSmartImportAfterSuccessfulImport();
  }
}

// 保留旧函数名供既有页面调用，但分别进入订单或班报入口。
async function uploadOrderFile(file) { return previewSmartImportFiles(file ? [file] : [], "order"); }
async function uploadShiftReportFiles(files) { return previewSmartImportFiles(files, "shift_report"); }

async function loadDashboardDays() {
  const select = el("business-day-select");
  if (!select) return [];
  const payload = await fetchJson("/api/business-days");
  const days = payload.days || [];
  select.innerHTML = days.length
    ? days.map((item) => `<option value="${item.business_date}">${item.business_date}</option>`).join("")
    : `<option value="">暂无历史</option>`;
  // 重建选项后让下拉显示与当前数据保持一致，否则浏览器默认选中第一项，
  // 会出现“下拉显示 A 日、页面数据还是 B 日”的脱节。
  const stillExists = days.some((item) => item.business_date === activeBusinessDate);
  select.value = stillExists ? activeBusinessDate : (days[0]?.business_date ?? "");
  return days;
}

async function loadCurrentDashboard() {
  try {
    const days = await loadDashboardDays();
    const current = el("business-day-select")?.value;
    if (days.length) await loadDashboardDay(current || days[0].business_date);
    else renderDashboardPayload(null);
  } catch {
    renderDashboardPayload(null);
  }
}

function renderFirstUseImportCard(hasOrderDays) {
  const card = el("first-use-import-card");
  if (card) card.hidden = Boolean(hasOrderDays);
}

function setStationSwitchStatus(type, text) {
  const target = el("station-switch-status");
  if (!target) return;
  target.className = `top-station-status ${type || ""}`;
  target.textContent = text || "";
}

function renderStationSwitcher(settings) {
  if (!settings) return;
  const stations = settings.stations || [];
  const active = settings.active_station || stations[0] || "";
  const select = el("station-select");
  if (select) {
    select.innerHTML = stations.length
      ? stations.map((name) => `<option value="${escapeAttribute(name)}"${name === active ? " selected" : ""}>${escapeAttribute(name)}</option>`).join("")
      : `<option value="">未配置站点</option>`;
  }
  const card = el("station-card-name");
  if (card && active) card.textContent = active;
}

async function switchActiveStation(name) {
  const select = el("station-select");
  const previous = stationSettings && stationSettings.active_station ? stationSettings.active_station : "";
  if (stationSettingsSaving) {
    if (select) select.value = previous;
    setStationSwitchStatus("warning", "站点配置保存中，请等待完成后再切换站点。");
    showToast("warning", "站点配置保存中，请等待完成后再切换站点。");
    return;
  }
  if (stationSettingsDirty) {
    if (select) select.value = previous;
    setStationSwitchStatus("warning", "请先保存或放弃站点配置，再切换站点。");
    showToast("warning", "请先保存或放弃站点配置，再切换站点。");
    return;
  }
  if (!name || name === previous) return;
  if (!(await guardPreviewNavigation())) { if (select) select.value = previous; return; }
  try {
    setStationSwitchStatus("loading", `正在切换到 ${name} ...`);
    const payload = await fetchJson("/api/settings/station");
    const settings = { ...payload.settings, active_station: name };
    const response = await fetchJson("/api/settings/station", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ settings }),
    });
    renderStationSettings(response.settings);
    setStationSwitchStatus("success", `已切换到站点 ${name}`);
    resetAnalyticsForStationSwitch();
    await loadCurrentDashboard();
    await loadImportBatches();
    await loadReportHistory();
    if (analyticsActiveView() === "analytics") loadAnalyticsDashboard();
    if (analyticsActiveView() === "customer-analysis") loadCustomerAnalysisView();
  } catch (error) {
    if (select) select.value = previous;
    setStationSwitchStatus("error", `站点切换失败：${error.message}`);
  }
}

async function loadDashboardDay(value) {
  if (!value) return;
  const payload = await fetchJson(`/api/business-days/${encodeURIComponent(value)}?include_analytics=false`);
  renderDashboardPayload(payload);
  await loadShiftForBusinessDay(value);
  await loadManualSupplements(value);
}

function renderDashboardPayload(payload) {
  if (!payload || !payload.business_date) {
    uploadId = null;
    activeBusinessDate = null;
    latestSummary = null;
    latestBusinessDayPayload = null;
    renderShiftReportPanel();
    setMessage("muted", "暂无历史订单，请上传订单明细。");
    renderTodayWorkspace(null);
    return;
  }
  uploadId = payload.upload_id || null;
  activeBusinessDate = payload.business_date;
  latestBusinessDayPayload = payload;
  if (el("supplement-business-date")) el("supplement-business-date").value = payload.business_date;
  latestSummary = payload.summary;
  renderShiftReportPanel();
  renderTodayWorkspace(payload);
}

function formatNumber(value) {
  return money.format(Number(value || 0));
}

function headingBlock(title, description) {
  var wrapper = document.createElement("div");
  var heading = document.createElement("h2");
  var copy = document.createElement("p");
  heading.textContent = title;
  copy.textContent = description;
  wrapper.className = "workflow-task-copy";
  wrapper.append(heading, copy);
  return wrapper;
}

function workflowButton(id, label, className) {
  var button = document.createElement("button");
  button.id = id;
  button.type = "button";
  button.className = className || "primary-button";
  button.textContent = label;
  return button;
}

function renderWorkflowStepOne(target) {
  target.replaceChildren();
  target.append(
    headingBlock(
      "上传今天的订单明细",
      "系统按表内支付时间识别业务日，不会按文件名或下载时间判断。",
    ),
    workflowButton("workflow-order-upload", "选择订单明细"),
  );
}

function renderWorkflowStepTwo(target, payload) {
  target.replaceChildren();
  target.append(
    headingBlock(
      "上传班报（可选）",
      "有班报时可继续核对；当天没有班报，也可明确使用订单数据出报。",
    ),
    workflowButton("workflow-shift-upload", "选择综合班报"),
    workflowButton("workflow-skip-shift-report", "暂不上传，使用订单数据继续", "secondary-button"),
  );
  renderWorkflowOrderContext(payload);
}

function renderWorkflowOrderContext(payload) {
  var context = el("workflow-context");
  var sources = payload && payload.source_batches ? payload.source_batches : [];
  var orderSource = sources.find(function findOrder(item) {
    return item.kind !== "shift_report";
  });
  context.replaceChildren();
  context.append(
    headingBlock("已导入的订单文件", orderSource ? orderSource.filename : "订单明细已导入"),
  );
}

function renderWorkflowStepThree(target, payload) {
  var rows = payload && payload.reconciliation ? payload.reconciliation : [];
  var shiftCheck = rows.find(function findShift(row) {
    return row.key === "shift_net_volume";
  });
  var issue = shiftCheck && shiftCheck.status === "difference";
  var result = document.createElement("div");
  var title = document.createElement("strong");
  var values = document.createElement("p");
  var detailButton = workflowButton("workflow-show-full-shift", "打开油交接班表", "secondary-button");
  result.className = issue ? "workflow-review warning" : "workflow-review success";
  title.textContent = issue ? "发现 1 项需要确认" : "核对通过";
  values.textContent = shiftCheck && shiftCheck.system_value != null
    ? "订单口径 " + formatNumber(shiftCheck.system_value) + " 升；班报口径 "
      + formatNumber(shiftCheck.reference_value) + " 升；差异 "
      + formatNumber(shiftCheck.difference) + " 升。"
    : "系统已完成订单与班报核对。";
  result.append(title, values, detailButton);
  target.replaceChildren(
    headingBlock("修订油交接班表并核对差异", "依次核对油枪走字、分类收款明细和现存实体油罐库存；系统已带入正确的油枪数据，只需复核，必要时可修改。"),
    result,
  );
  target.append(workflowButton(
    issue ? "workflow-acknowledge-difference" : "workflow-review-complete",
    issue ? "我已核对差异，继续确认" : "继续确认结果",
  ));
}

function renderWorkflowStepFour(target, payload) {
  var summary = payload && payload.summary ? payload.summary : {};
  var report = payload && payload.shift_report ? payload.shift_report : {};
  var comparison = report.comparison || {};
  var recap = document.createElement("dl");
  [
    ["订单业务日", payload.business_date || "—"],
    ["班报业务日", report.business_date || payload.business_date || "—"],
    ["订单口径总销量", formatNumber(summary.total_volume_liters) + " 升"],
    ["班报口径总销量", formatNumber(comparison.meter_gross_volume) + " 升"],
  ].forEach(function add(row) {
    var term = document.createElement("dt");
    var value = document.createElement("dd");
    term.textContent = row[0];
    value.textContent = row[1];
    recap.append(term, value);
  });
  target.replaceChildren(
    headingBlock(
      "确认班报与订单核对结果",
      "确认前仍可重新打开油交接班表修改；确认后即可进入最终报表预览。",
    ),
    recap,
    workflowButton("workflow-show-full-shift", "重新打开油交接班表", "secondary-button"),
    workflowButton("workflow-confirm-result", "确认班报核对结果"),
  );
}

function renderWorkflowStepFive(target, payload) {
  var orderOnly = payload && payload.shift_report_mode === "skipped";
  var missing = todaySupplementMissingCount(payload);
  target.replaceChildren(
    headingBlock(
      orderOnly ? "生成仅订单数据报表" : "生成今天的经营报表",
      orderOnly
        ? "本次报表仅基于订单数据；以后补传班报后，需要重新核对并生成报表。"
        : (missing ? `仍有 ${missing} 项补充信息未完成；可在报表预览中直接补录，也可以先生成，报表会明确标为待录入。` : "补充信息已完整，系统将生成销售日报、支付汇总和班报核对表。"),
    ),
  );
  if (missing) target.append(workflowButton("workflow-open-supplements", "去报表预览补录", "secondary-button"));
  if (orderOnly) target.append(workflowButton("workflow-upload-shift-report", "补传班报", "secondary-button"));
  target.append(workflowButton("workflow-open-report-preview", "预览并生成报表"));
  if (payload && payload.latest_report && payload.latest_report.generated && !payload.latest_report.needs_regeneration) {
  }
}

function renderCurrentWorkflowTask(step, payload) {
  var target = el("workflow-current-task");
  if (step === 1) renderWorkflowStepOne(target);
  else if (step === 2) renderWorkflowStepTwo(target, payload);
  else if (step === 3) renderWorkflowStepThree(target, payload);
  else if (step === 4) renderWorkflowStepFour(target, payload);
  else renderWorkflowStepFive(target, payload);
}

function renderWorkflowProgress(state) {
  document.querySelectorAll("[data-workflow-step]").forEach(function update(step) {
    var stepNumber = Number(step.dataset.workflowStep);
    // 仅订单出报时，班报相关步骤是“已跳过”而非“已完成”，避免误导
    var skippedShiftStep = Boolean(state.orderOnly) && stepNumber >= 2 && stepNumber <= 4;
    var status = step.querySelector("small");
    step.classList.toggle("complete", !skippedShiftStep && (stepNumber < state.currentStep || state.complete));
    step.classList.toggle("skipped", skippedShiftStep);
    step.classList.toggle("current", stepNumber === state.currentStep && !state.complete);
    if (status) {
      status.textContent = skippedShiftStep
        ? "已跳过"
        : (stepNumber < state.currentStep || state.complete
          ? "已完成"
          : (stepNumber === state.currentStep ? "当前步骤" : "等待"));
    }
  });
}

function updateTodayNavigationStatus(state) {
  var status = el("today-nav-status");
  var completion = el("today-completion-status");
  var text = state.complete ? "今日已完成" : "进行到第 " + state.currentStep + " 步";
  if (status) status.textContent = text;
  if (completion) completion.textContent = text;
}

function renderCompletedKpis(summary, targetId) {
  var target = el(targetId || "completed-kpi-strip");
  if (!target) return;
  var items = [
    ["实收金额", formatNumber(summary.paid_amount) + " 元"],
    ["总销量", formatNumber(summary.total_volume_liters) + " 升"],
    ["油品订单", formatNumber(summary.total_fuel_orders) + " 单"],
    ["充值金额", formatNumber(summary.recharge_amount) + " 元"],
  ];
  target.replaceChildren();
  items.forEach(function add(item) {
    var wrapper = document.createElement("div");
    var label = document.createElement("span");
    var value = document.createElement("strong");
    label.textContent = item[0];
    value.textContent = item[1];
    wrapper.append(label, value);
    target.append(wrapper);
  });
}

function renderCompletedReportBand(report) {
  var list = el("completed-report-list");
  var names = {
    sales_daily: "销售日报",
    payment_detail: "支付汇总",
    shift_handover: "班报核对表",
  };
  list.replaceChildren();
  Object.keys(report.files || {}).forEach(function add(type) {
    var row = document.createElement("div");
    var name = document.createElement("strong");
    var filename = document.createElement("span");
    name.textContent = names[type] || type;
    filename.textContent = report.files[type].filename;
    row.append(name, filename);
    list.append(row);
  });
}

function renderCompletedDonut(targetId, rows, valueKey) {
  var target = el(targetId);
  var isPayment = targetId.indexOf("payment") >= 0;
  var chartId = targetId + "-donut";
  var totalId = targetId + "-total";
  var legendId = targetId + "-legend";
  var heading = document.createElement("h2");
  var body = document.createElement("div");
  var chart = document.createElement("div");
  var legend = document.createElement("div");
  var total = (rows || []).reduce(function sum(value, row) {
    return value + Number(row[valueKey] || 0);
  }, 0);
  heading.textContent = isPayment ? "支付方式占比" : "油品销量占比";
  body.className = "completed-chart-body";
  chart.id = chartId;
  chart.className = "donut-chart";
  legend.id = legendId;
  body.append(chart, legend);
  target.replaceChildren(heading, body);
  renderDonutSvg(chartId, totalId, rows, valueKey, total);
  renderLegend(legendId, rows, valueKey, 3);
}

function renderCompletedDashboard(payload) {
  var orderOnly = payload && payload.shift_report_mode === "skipped";
  var completionMark = el("completed-completion-mark");
  var confirmationStatus = el("completed-confirmation-status");
  var uploadShift = el("completed-upload-shift-report");
  el("completed-date").textContent = payload.business_date || "";
  if (completionMark) completionMark.textContent = orderOnly ? "订单版报表已生成" : "报表已生成";
  if (confirmationStatus) confirmationStatus.textContent = orderOnly ? "班报未上传 · 可随时补传" : "班报核对已确认";
  if (uploadShift) uploadShift.hidden = !orderOnly;
  renderCompletedReportBand(payload.latest_report || { files: {} });
}

function renderTodayDashboardEntry(payload, visible) {
  var panel = el("today-dashboard-entry");
  if (!panel) return;
  panel.hidden = !visible || !(payload && payload.summary);
}

function triggerDownload(url, filename) {
  var link = document.createElement("a");
  link.href = url;
  // 强制按下载处理，避免浏览器把当前标签导航到文件接口地址
  link.download = filename || "";
  link.rel = "noopener";
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

function todaySupplementMissingCount(payload) {
  return (payload?.supplement_requirements || []).filter((item) => item.status === "missing").length;
}

function renderTodayWorkspace(payload) {
  latestBusinessDayPayload = payload || null;
  var state = PetrolWorkflow.derive(payload);
  if (forcedWorkflowStep !== null && payload && payload.summary) {
    state = {
      mode: "workflow",
      currentStep: forcedWorkflowStep,
      complete: false,
      attentionCount: state.attentionCount,
      orderOnly: state.orderOnly,
    };
  }
  var dateLabel = el("today-business-date");
  if (dateLabel) dateLabel.textContent = payload && payload.business_date
    ? "业务日 " + payload.business_date
    : "当前业务日";
  renderWorkflowProgress(state);
  updateTodayNavigationStatus(state);
  el("today-header").hidden = state.mode === "dashboard";
  el("workflow-steps").hidden = state.mode === "dashboard";
  el("workflow-current-task").hidden = state.mode === "dashboard";
  // 文件摘要只属于“上传班报”步骤；进入核对、确认或出报后不保留空白/陈旧摘要条。
  el("workflow-context").hidden = state.mode === "dashboard" || state.currentStep !== 2;
  el("completed-dashboard").hidden = state.mode !== "dashboard";
  renderTodayDashboardEntry(payload, state.mode !== "dashboard");
  if (state.mode === "dashboard") {
    renderCompletedDashboard(payload);
    return;
  }
  renderCurrentWorkflowTask(state.currentStep, payload);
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
  forcedWorkflowStep = null;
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
  var list = el("business-day-history-list");
  if (!list) return;
  list.innerHTML = "";
  if (!rows.length) {
    renderEmptyState(list, "还没有历史业务日", "完成当天五步工作后，结果会按业务日保存在这里。");
    return;
  }
  rows.forEach(function appendHistoryRow(payload) {
    var summary = payload.summary || {};
    var article = document.createElement("article");
    article.className = "business-day-row";

    var main = document.createElement("div");
    main.className = "business-day-row-main";
    var title = document.createElement("strong");
    title.textContent = payload.business_date || "--";
    var status = document.createElement("span");
    status.className = "status-pill";
    status.textContent = historyStatusLabel(payload);
    main.appendChild(title);
    main.appendChild(status);

    var metrics = document.createElement("div");
    metrics.className = "business-day-row-metrics";
    metrics.textContent = payload.order_count
      ? "销售额 ¥" + money.format(Number(summary.paid_amount || 0)) +
        " · 销量 " + money.format(Number(summary.total_volume_liters || 0)) + " L" +
        " · 订单记录 " + String(payload.order_count) + " 条" +
        " · 数据来源 " + String(payload.source_count || 0) + " 个"
      : "订单明细已删除 · 保留班报来源 " + String(payload.source_count || 0) + " 个";

    var openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "secondary-button";
    openButton.dataset.historyDate = payload.business_date || "";
    openButton.textContent = "查看";

    article.appendChild(main);
    article.appendChild(metrics);
    article.appendChild(openButton);
    list.appendChild(article);
  });
}

async function loadBusinessDayHistory() {
  var list = el("business-day-history-list");
  if (list) {
    list.hidden = false;
    renderEmptyState(list, "正在加载历史业务日", "请稍候，正在汇总已保存的业务日。");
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
    renderEmptyState(list, "历史业务日加载失败", friendlyErrorMessage(error));
    return [];
  }
}

function appendHistoryMetric(target, labelText, valueText) {
  var item = document.createElement("div");
  var label = document.createElement("span");
  var value = document.createElement("strong");
  label.textContent = labelText;
  value.textContent = valueText;
  item.append(label, value);
  target.appendChild(item);
}

function renderHistorySection(section, payload) {
  var target = el("history-detail-content");
  var corrections = el("history-correction-tools");
  document.querySelectorAll("[data-history-section]").forEach(function update(button) {
    button.classList.toggle("active", button.dataset.historySection === section);
  });
  if (corrections) corrections.hidden = section !== "corrections";
  target.replaceChildren();

  if (section === "results") {
    if (!payload.summary) {
      renderEmptyState(target, "订单明细已删除", "该业务日仍保留综合班报。请在“数据来源”中继续删除或重新导入订单明细。");
      return;
    }
    var heading = headingBlock("业务日 " + payload.business_date, "已保存的经营结果只读展示，不会改变今日工作状态。");
    var strip = document.createElement("section");
    strip.className = "kpi-strip history-kpi-strip";
    appendHistoryMetric(strip, "实收金额", formatNumber(payload.summary && payload.summary.paid_amount) + " 元");
    appendHistoryMetric(strip, "总销量", formatNumber(payload.summary && payload.summary.total_volume_liters) + " 升");
    appendHistoryMetric(strip, "油品订单", formatNumber(payload.summary && payload.summary.total_fuel_orders) + " 单");
    appendHistoryMetric(strip, "充值金额", formatNumber(payload.summary && payload.summary.recharge_amount) + " 元");
    target.append(heading, strip);
    return;
  }

  if (section === "reports") {
    var report = payload.latest_report || { files: {} };
    var files = Object.keys(report.files || {});
    if (!files.length) {
      renderEmptyState(
        target,
        report.needs_regeneration ? "数据来源已变化，旧报表已失效" : "该业务日还没有报表",
        report.needs_regeneration ? "请重新核对并生成报表，新的三张表会包含当前班报数据。" : "确认结果后，可回到今日工作生成正式报表。",
      );
      return;
    }
    files.forEach(function appendReport(type) {
      var row = document.createElement("div");
      var name = document.createElement("strong");
      var filename = document.createElement("span");
      var download = document.createElement("button");
      name.textContent = { sales_daily: "销售日报", payment_detail: "支付汇总", shift_handover: "班报核对表" }[type] || type;
      filename.textContent = report.files[type].filename;
      download.type = "button";
      download.className = "text-button";
      download.dataset.reportDownload = report.files[type].download_url;
      download.dataset.reportFilename = report.files[type].filename;
      download.textContent = "下载";
      row.className = "history-report-row";
      row.append(name, filename, download);
      target.appendChild(row);
    });
    return;
  }

  if (section === "sources") {
    var sources = payload.source_batches || [];
    if (!sources.length) {
      renderEmptyState(target, "没有来源文件记录", "该业务日尚未保存可追溯的导入批次。");
      return;
    }
    sources.forEach(function appendSource(source) {
      var row = document.createElement("article");
      var copy = document.createElement("div");
      var badge = document.createElement("span");
      var name = document.createElement("strong");
      var meta = document.createElement("span");
      var remove = document.createElement("button");
      var isShiftReport = source.kind === "shift_report";
      badge.className = "kind-badge " + (isShiftReport ? "shift-report" : "order");
      badge.textContent = isShiftReport ? "班报" : "订单";
      name.textContent = source.filename || "来源文件";
      meta.textContent = "导入时间 " + (source.created_at || "--")
        + (isShiftReport ? " · 综合班报 · " + (source.gun_count || 0) + " 枪" : "");
      copy.append(badge, name, meta);
      remove.type = "button";
      remove.className = "text-button danger";
      remove.dataset.historyDeleteSource = source.id;
      remove.textContent = "删除错误文件";
      row.className = "history-source-row";
      row.append(copy, remove);
      target.appendChild(row);
    });
    return;
  }

  if (section === "attention") {
    var issues = (payload.reconciliation || []).filter(function isIssue(row) {
      return row.status !== "matched";
    });
    if (!issues.length) {
      renderEmptyState(target, "没有待处理事项", "订单、班报和补充数据的核对结果正常。");
      return;
    }
    issues.forEach(function appendIssue(issue) {
      var row = document.createElement("article");
      var title = document.createElement("strong");
      var detail = document.createElement("span");
      title.textContent = issue.label || "待核对事项";
      detail.textContent = issue.message || (issue.difference != null ? "差异 " + formatNumber(issue.difference) : "需要人工核对");
      row.className = "history-attention-row";
      row.append(title, detail);
      target.appendChild(row);
    });
    return;
  }

  target.appendChild(headingBlock("修正与补充数据", "请只在有明确凭据时补录，保存后需要重新核对并生成报表。"));
  if (el("supplement-business-date")) el("supplement-business-date").value = payload.business_date;
  loadManualSupplements(payload.business_date);
}

async function openHistoricalBusinessDay(date, section) {
  var requestToken = ++historyDetailRequestToken;
  var list = el("business-day-history-list");
  var detail = el("history-day-detail");
  var target = el("history-detail-content");
  historicalBusinessDayPayload = null;
  if (list) list.hidden = true;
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
    if (list) list.hidden = false;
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
    if (el("business-day-history-list")) el("business-day-history-list").hidden = false;
    if (el("history-day-detail")) el("history-day-detail").hidden = true;
  }
}

function renderSourceBatches(batches) {
  const panel = el("source-batches-panel");
  const target = el("source-batches-list");
  if (!panel || !target) return;
  sourceBatches = Array.isArray(batches) ? batches : [];
  if (!sourceBatches.length) {
    panel.hidden = true;
    target.innerHTML = "";
    return;
  }
  panel.hidden = false;
  target.innerHTML = sourceBatches.map((batch) => {
    const counts = batch.order_counts || {};
    return `<article class="import-row source-batch-row">
      <div class="import-row-main">
        <strong>${escapeAttribute(batch.filename)}</strong>
        <span>导入时间 ${batch.created_at || "--"}</span>
      </div>
      <div class="import-row-counts">
        <span>油品 ${counts.fuel || 0}</span>
        <span>充值 ${counts.recharge || 0}</span>
        <span>便利店 ${counts.store || 0}</span>
        <strong>合计 ${counts.total || 0}</strong>
      </div>
      <button type="button" class="ghost-button danger" data-delete-source="${escapeAttribute(batch.id)}">删除</button>
    </article>`;
  }).join("");
}

function renderManualSupplement(supplement) {
  const data = supplement?.data || {};
  if (el("non-oil-cash-amount")) el("non-oil-cash-amount").value = data.cash_amount ?? "";
  if (el("non-oil-payment-method")) el("non-oil-payment-method").value = data.payment_method || "现金";
  if (el("non-oil-recorded-by")) el("non-oil-recorded-by").value = supplement?.recorded_by || "";
  if (el("non-oil-reason")) el("non-oil-reason").value = supplement?.reason || "";
  const status = el("non-oil-supplement-status");
  if (!status) return;
  status.textContent = supplement
    ? `已保存：${supplement.updated_at || ""}，补录人 ${supplement.recorded_by || "未填写"}。`
    : "当前业务日尚未补录非油品现金/POS金额。";
}

function escapeAttribute(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function settingsMapRows(kind, rows) {
  const target = el(kind === "gun" ? "settings-gun-map" : "settings-tank-map");
  if (!target) return;
  const idField = kind === "gun" ? "gun_no" : "tank_no";
  const oils = kind === "gun" ? ["92#", "95#", "0#"] : ["柴油", "92#", "95#", "0#"];
  target.innerHTML = rows.map((row, index) => `<div class="settings-map-row">
    <input aria-label="${kind === "gun" ? "枪号" : "罐号"}" type="number" min="1" value="${escapeAttribute(row[idField])}" data-settings-map="${kind}" data-settings-index="${index}" data-settings-field="${idField}" />
    <select aria-label="油品" data-settings-map="${kind}" data-settings-index="${index}" data-settings-field="oil">${oils.map((oil) => `<option value="${oil}"${row.oil === oil ? " selected" : ""}>${oil}</option>`).join("")}</select>
    <button type="button" class="ghost-button" data-remove-settings-map="${kind}" data-settings-index="${index}" aria-label="删除配置">删除</button>
  </div>`).join("");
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
  stationSettings = settings || null;
  if (!stationSettings) return;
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
  try {
    const payload = await fetchJson("/api/settings/station");
    renderStationSettings(payload.settings);
    renderStationSwitcher(payload.settings);
    await loadStationList();
  } catch (error) {
    const status = el("station-settings-status");
    if (status) status.textContent = `读取配置失败：${error.message}`;
  }
}

function setStationManageStatus(text) {
  const status = el("station-manage-status");
  if (status) status.textContent = text || "";
}

function renderStationManagement(rows) {
  const target = el("station-manage-list");
  if (!target) return;
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) {
    target.innerHTML = "";
    return;
  }
  target.innerHTML = list.map((row) => `<article class="station-manage-row">
    <div class="station-manage-main">
      <strong>${escapeAttribute(row.station_name)}</strong>
      ${row.active ? '<span class="station-badge">当前</span>' : ""}
      <span>业务日 ${row.business_day_count || 0} 天</span>
    </div>
    <button type="button" class="ghost-button danger" data-delete-station="${escapeAttribute(row.station_name)}"${row.active ? ' disabled title="当前站点不可删除"' : ""}>删除</button>
  </article>`).join("");
}

async function loadStationList() {
  if (!el("station-manage-list")) return;
  try {
    const payload = await fetchJson("/api/settings/stations");
    renderStationManagement(payload.stations || []);
  } catch (error) {
    setStationManageStatus(`站点列表加载失败：${error.message}`);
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

async function saveStationSettings() {
  if (!stationSettings) await loadStationSettings();
  if (!stationSettings) throw new Error("站点配置尚未加载完成。");
  stationSettingsSaving = true;
  const stationSelect = el("station-select");
  if (stationSelect) stationSelect.disabled = true;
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
    renderStationSettings(response.settings);
    const status = el("station-settings-status");
    if (status) status.textContent = "站点配置已保存；新边界仅影响此后新导入订单的业务日归属，已保存业务日和历史报表不变。";
    showToast("success", "站点配置已保存。");
  } finally {
    stationSettingsSaving = false;
    if (stationSelect) stationSelect.disabled = false;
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
    await loadImportBatches();
    await loadReportHistory();
  } catch (error) {
    const message = "数据已重新分析，页面刷新失败，请手动刷新。";
    const status = el("station-settings-status");
    if (status) status.textContent = message;
    showToast("warning", message);
  }
}

function emptyPriceDetailRow() {
  return { oil: "92#", unit_price: "", today_volume: "", previous_volume: "", traffic_count: "", cumulative_tons: "" };
}

function renderPriceDetailSupplement(supplement) {
  const rows = supplement?.data?.rows;
  priceDetailRows = Array.isArray(rows) ? rows.map((row) => ({ ...emptyPriceDetailRow(), ...row })) : [];
  if (el("price-detail-recorded-by")) el("price-detail-recorded-by").value = supplement?.recorded_by || "";
  if (el("price-detail-reason")) el("price-detail-reason").value = supplement?.reason || "";
  const status = el("price-detail-supplement-status");
  if (status) {
    status.textContent = supplement
      ? `已保存 ${priceDetailRows.length} 条明细：${supplement.updated_at || ""}，补录人 ${supplement.recorded_by || "未填写"}。`
      : "未补录时，销售日报会明确标注“待录入”，不会伪造客户快报明细。";
  }
  renderPriceDetailRows();
}

function renderPriceDetailRows() {
  const target = el("price-detail-rows");
  if (!target) return;
  if (!priceDetailRows.length) {
    target.innerHTML = `<p class="field-hint">尚无明细行。请依据客户快报或经核对的单价明细新增。</p>`;
    return;
  }
  target.innerHTML = `<div class="price-detail-head"><span>油品</span><span>单价</span><span>今日销量(L)</span><span>前日销量(L)</span><span>车流量</span><span>累计吨数</span><span></span></div>${priceDetailRows.map((row, index) => `<div class="price-detail-row">
    <select data-price-detail-field="oil" data-price-detail-index="${index}"><option value="92#"${row.oil === "92#" ? " selected" : ""}>92#</option><option value="95#"${row.oil === "95#" ? " selected" : ""}>95#</option><option value="0#"${row.oil === "0#" ? " selected" : ""}>0#</option></select>
    ${["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"].map((field) => `<input data-price-detail-field="${field}" data-price-detail-index="${index}" type="number" step="0.01" inputmode="decimal" value="${escapeAttribute(row[field])}" />`).join("")}
    <button type="button" class="ghost-button" data-remove-price-detail-index="${index}">删除</button>
  </div>`).join("")}`;
}

async function savePriceDetailSupplement() {
  const businessDate = el("supplement-business-date")?.value || activeBusinessDate;
  if (!businessDate) throw new Error("请先选择业务日。");
  if (!priceDetailRows.length) throw new Error("请至少新增一条快报单价明细。");
  const required = ["unit_price", "today_volume", "previous_volume", "traffic_count", "cumulative_tons"];
  const incomplete = priceDetailRows.find((row) => required.some((field) => row[field] === "" || row[field] == null));
  if (incomplete) throw new Error("请完整填写每条快报明细的单价、销量、车流量和累计吨数。");
  const rows = priceDetailRows.map((row) => ({
    oil: row.oil,
    unit_price: Number(row.unit_price),
    today_volume: Number(row.today_volume),
    previous_volume: Number(row.previous_volume),
    traffic_count: Number(row.traffic_count),
    cumulative_tons: Number(row.cumulative_tons),
  }));
  const payload = await fetchJson(`/api/business-days/${encodeURIComponent(businessDate)}/supplements/price_detail`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      data: { rows },
      recorded_by: el("price-detail-recorded-by")?.value.trim() || "",
      reason: el("price-detail-reason")?.value.trim() || "",
    }),
  });
  renderPriceDetailSupplement(payload.supplement);
  setMessage("success", `${businessDate} 的快报单价明细已保存，后续销售日报会使用该明细。`);
  showToast("success", `${businessDate} 的快报单价明细已保存。`);
}

async function loadManualSupplements(businessDate) {
  if (!businessDate) return;
  try {
    const payload = await fetchJson(`/api/business-days/${encodeURIComponent(businessDate)}/supplements`);
    renderManualSupplement(payload.supplements?.non_oil);
    renderPriceDetailSupplement(payload.supplements?.price_detail);
  } catch {
    renderManualSupplement(null);
    renderPriceDetailSupplement(null);
  }
}

async function saveNonOilSupplement() {
  const businessDate = el("supplement-business-date")?.value || activeBusinessDate;
  const amount = el("non-oil-cash-amount")?.value;
  if (!businessDate) throw new Error("请先选择业务日。");
  if (amount === "" || amount == null) throw new Error("请填写非油品现金/POS金额；未知金额请暂不保存。");
  const payload = await fetchJson(`/api/business-days/${encodeURIComponent(businessDate)}/supplements/non_oil`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      data: { cash_amount: Number(amount), payment_method: el("non-oil-payment-method")?.value || "现金" },
      recorded_by: el("non-oil-recorded-by")?.value.trim() || "",
      reason: el("non-oil-reason")?.value.trim() || "",
    }),
  });
  renderManualSupplement(payload.supplement);
  if (businessDate === activeBusinessDate) await loadDashboardDay(businessDate);
  setMessage("success", `${businessDate} 的非油品补录已保存，后续生成报表会自动使用该口径。`);
  showToast("success", `${businessDate} 的非油品补录已保存。`);
}

function applyShiftPayload(payload) {
  if (!payload) return;
  const tanks = payload.tank_rows?.length ? payload.tank_rows : defaultTankRows;
  tankRecords = tanks.map((row) => ({
    opening_total_height: "",
    opening_water_height: "",
    opening_liters: "",
    incoming_liters: "",
    transfer_liters: "",
    closing_total_height: "",
    closing_liters: "",
    ...row,
  }));
}

async function loadShiftForBusinessDay(businessDate) {
  if (!businessDate) return;
  try {
    applyShiftPayload(await fetchJson(`/api/shifts/${encodeURIComponent(businessDate)}`));
    renderShiftReportPanel();
  } catch {
    // The dashboard remains available when a shift has not been created yet.
  }
}

function renderSummary(summary) {
  if (!summary) {
    ["oil-donut-total", "payment-donut-total"].forEach((id) => {
      const node = el(id);
      if (node) node.textContent = "--";
    });
    renderDonutSvg("oil-donut", "oil-donut-total", [], "volume", 0);
    renderDonutSvg("payment-donut", "payment-donut-total", [], "amount", 0);
    renderLegend("oil-chart", [], "volume");
    renderLegend("payment-chart", [], "amount");
    renderAlerts(null);
    return;
  }
  renderDonutSvg("oil-donut", "oil-donut-total", summary.oil_breakdown || [], "volume", summary.total_volume_liters || 0);
  renderLegend("oil-chart", summary.oil_breakdown || [], "volume");
  renderDonutSvg("payment-donut", "payment-donut-total", summary.payment_breakdown || [], "amount", summary.paid_amount || 0);
  renderLegend("payment-chart", summary.payment_breakdown || [], "amount");
  renderChartDetail(activeChartDetail);
  renderAlerts(summary);
}

// 环比徽标：正红负绿（全站统一），previous 为空或为 0 时显示"—"。
function setDeltaBadge(id, current, previous) {
  const node = el(id);
  if (!node) return;
  const prev = Number(previous);
  if (previous === null || previous === undefined || !Number.isFinite(prev) || prev === 0) {
    node.className = "delta-badge flat";
    node.textContent = "较前一日 —";
    return;
  }
  const ratio = ((num(current) - prev) / Math.abs(prev)) * 100;
  const direction = ratio > 0.004 ? "up" : ratio < -0.004 ? "down" : "flat";
  const arrow = direction === "up" ? "↑ +" : direction === "down" ? "↓ -" : "±";
  node.className = `delta-badge ${direction}`;
  node.textContent = `较前一日 ${arrow}${Math.abs(ratio).toFixed(1)}%`;
}

function renderHero(payload) {
  const hero = el("dashboard-hero");
  if (!hero) return;
  const summary = payload?.summary || null;
  const previous = payload?.previous_summary || null;
  const stationName = stationSettings?.active_station || el("station-select")?.value || "";
  const setValue = (id, value) => {
    const node = el(id);
    if (node) node.textContent = value;
  };
  if (!summary) {
    ["hero-paid", "hero-volume", "hero-orders", "hero-recharge"].forEach((id) => setValue(id, "—"));
    ["hero-paid-delta", "hero-volume-delta", "hero-orders-delta", "hero-recharge-delta"].forEach((id) => setDeltaBadge(id, null, null));
    setValue("hero-context", "暂无业务日数据");
    setValue("hero-updated-at", "");
    const empty = el("hero-empty");
    if (empty) empty.hidden = false;
    return;
  }
  setValue("hero-paid", money.format(summary.paid_amount || 0));
  setValue("hero-volume", money.format(summary.total_volume_liters || 0));
  setValue("hero-orders", money.format(summary.total_fuel_orders || 0));
  setValue("hero-recharge", money.format(summary.recharge_amount || 0));
  setDeltaBadge("hero-paid-delta", summary.paid_amount, previous?.paid_amount);
  setDeltaBadge("hero-volume-delta", summary.total_volume_liters, previous?.total_volume_liters);
  setDeltaBadge("hero-orders-delta", summary.total_fuel_orders, previous?.total_fuel_orders);
  setDeltaBadge("hero-recharge-delta", summary.recharge_amount, previous?.recharge_amount);
  setValue("hero-context", `业务日 ${payload.business_date}${stationName ? ` · ${stationName}` : ""}`);
  setValue("hero-updated-at", `数据更新于 ${new Date().toLocaleTimeString("zh-CN", { hour12: false })}`);
  const empty = el("hero-empty");
  if (empty) empty.hidden = true;
}

// Catmull-Rom 转三次贝塞尔，生成平滑折线路径。
function smoothLinePath(coords) {
  if (coords.length < 2) return "";
  let d = `M ${coords[0][0].toFixed(1)} ${coords[0][1].toFixed(1)}`;
  for (let i = 0; i < coords.length - 1; i += 1) {
    const p0 = coords[Math.max(0, i - 1)];
    const p1 = coords[i];
    const p2 = coords[i + 1];
    const p3 = coords[Math.min(coords.length - 1, i + 2)];
    const c1x = p1[0] + (p2[0] - p0[0]) / 6;
    const c1y = p1[1] + (p2[1] - p0[1]) / 6;
    const c2x = p2[0] - (p3[0] - p1[0]) / 6;
    const c2y = p2[1] - (p3[1] - p1[1]) / 6;
    d += ` C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  return d;
}

function renderTrendLineSvg(points, series) {
  const valueKey = series === "amount" ? "paid_amount" : "total_volume_liters";
  const unit = series === "amount" ? "元" : "升";
  const color = series === "amount" ? "#1677e8" : "#0a7d3a";
  const width = 960;
  const height = 260;
  const top = 20;
  const bottom = 40;
  const left = 64;
  const right = 20;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const values = points.map((point) => num(point[valueKey]));
  const maxValue = Math.max(...values, 1);
  const tickMax = Math.ceil(maxValue / 100) * 100 || 1;
  const gridlines = [0, 0.25, 0.5, 0.75, 1].map((ratio) => {
    const y = top + plotHeight - ratio * plotHeight;
    return `<line class="trend-gridline" x1="${left}" y1="${y.toFixed(1)}" x2="${width - right}" y2="${y.toFixed(1)}" />
    <text class="trend-axis-label" x="${left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end">${money.format(tickMax * ratio)}</text>`;
  }).join("");
  const slot = plotWidth / Math.max(points.length - 1, 1);
  const coords = points.map((point, index) => [
    points.length === 1 ? left + plotWidth / 2 : left + slot * index,
    top + plotHeight - (num(point[valueKey]) / tickMax) * plotHeight,
  ]);
  const line = `<path class="trend-line" d="${smoothLinePath(coords)}" stroke="${color}" />`;
  const dots = points.map((point, index) => {
    const [x, y] = coords[index];
    return `<circle class="trend-point" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="${color}"><title>${point.date}：${money.format(num(point[valueKey]))} ${unit}</title></circle>
    <text class="trend-axis-label trend-date-label" x="${x.toFixed(1)}" y="${height - bottom + 22}" text-anchor="middle">${String(point.date).slice(5)}</text>`;
  }).join("");
  return `<svg class="trend-chart-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="近期经营趋势折线图">${gridlines}${line}${dots}</svg>`;
}

function renderTrendChartInto(target, analytics, summary) {
  if (!target) return;
  document.querySelectorAll("[data-trend-series]").forEach((chip) => {
    chip.classList.toggle("active", chip.dataset.trendSeries === activeTrendSeries);
  });
  const points = (analytics?.forecast?.history || []).map((item) => ({ ...item }));
  if (summary && activeBusinessDate && !points.some((item) => String(item.date) === String(activeBusinessDate))) {
    // forecast.history 最多 7 天；当前日不在窗口内时用当前 summary 补上最后一点。
    points.push({
      date: activeBusinessDate,
      total_volume_liters: num(summary.total_volume_liters),
      paid_amount: num(summary.paid_amount),
    });
  }
  points.sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const recent = points.slice(-14);
  if (recent.length < 2) {
    target.className = "trend-chart empty-state";
    target.innerHTML = `<strong>暂无趋势数据</strong><span>至少需要 2 个有订单数据的业务日。</span>`;
    return;
  }
  target.className = "trend-chart";
  target.innerHTML = renderTrendLineSvg(recent, activeTrendSeries);
}

function renderTrendChart(analytics, summary) {
  renderTrendChartInto(el("trend-chart"), analytics, summary);
}

function chartTypeFromTarget(targetId) {
  return targetId.includes("payment") ? "payment" : "oil";
}

function renderDonutSvg(targetId, totalId, rows, valueKey, totalValue) {
  const target = el(targetId);
  if (!target) return;
  const type = chartTypeFromTarget(targetId);
  const total = Number(totalValue || 0);
  const radius = 78;
  const innerRadius = 54;
  const center = 100;
  let start = -90;
  const paths = (rows || []).map((row, index) => {
    const value = Number(row[valueKey] || 0);
    const degrees = total > 0 ? (value / total) * 360 : 0;
    const large = degrees > 180 ? 1 : 0;
    const end = start + Math.max(0, degrees - SEGMENT_OVERLAP_DEGREES);
    const startRad = (Math.PI / 180) * start;
    const endRad = (Math.PI / 180) * end;
    const x1 = center + radius * Math.cos(startRad);
    const y1 = center + radius * Math.sin(startRad);
    const x2 = center + radius * Math.cos(endRad);
    const y2 = center + radius * Math.sin(endRad);
    const innerX1 = center + innerRadius * Math.cos(startRad);
    const innerY1 = center + innerRadius * Math.sin(startRad);
    const innerX2 = center + innerRadius * Math.cos(endRad);
    const innerY2 = center + innerRadius * Math.sin(endRad);
    const active = activeSegment.type === type && activeSegment.index === index ? " active" : "";
    start += degrees;
    return `<path class="donut-segment${active}" data-chart-type="${type}" data-segment-index="${index}" d="M ${x1} ${y1} A ${radius} ${radius} 0 ${large} 1 ${x2} ${y2} L ${innerX2} ${innerY2} A ${innerRadius} ${innerRadius} 0 ${large} 0 ${innerX1} ${innerY1} Z" fill="${palette[index % palette.length]}" stroke="${palette[index % palette.length]}" />`;
  }).join("");
  target.classList.toggle("has-data", Boolean(paths));
  target.innerHTML = `
    <svg class="donut-svg" viewBox="0 0 200 200" aria-hidden="true">${paths || `<circle class="donut-empty" cx="100" cy="100" r="${radius}" />`}</svg>
    <span id="${totalId}">${total ? money.format(total) : "--"}</span>
    <small>${type === "payment" ? "总金额(元)" : "总销量(升)"}</small>
  `;
}

function renderLegend(targetId, rows, valueKey, maxRows = 8) {
  const target = el(targetId);
  if (!target) return;
  const type = chartTypeFromTarget(targetId);
  const total = (rows || []).reduce((sum, row) => sum + Number(row[valueKey] || 0), 0);
  if (!rows || rows.length === 0 || total <= 0) {
    target.className = "legend-list empty";
    target.textContent = "上传后显示";
    return;
  }
  const visibleRows = rows.slice(0, maxRows);
  target.className = "legend-list rank-list";
  target.innerHTML = visibleRows.map((row, index) => {
    const value = Number(row[valueKey] || 0);
    const percent = total ? ((value / total) * 100).toFixed(2) : "0.00";
    const active = activeSegment.type === type && activeSegment.index === index ? " active" : "";
    const rank = index < 3
      ? `<span class="rank-medal rank-${index + 1}" aria-label="第${index + 1}名">${index + 1}</span>`
      : `<span class="rank-index">${index + 1}</span>`;
    return `<button class="legend-row rank-row${active}" style="--legend-color:${palette[index % palette.length]}" type="button" data-chart-type="${type}" data-segment-index="${index}">
      ${rank}<i class="legend-dot" style="background:${palette[index % palette.length]}"></i><strong>${row.name}</strong><span>${money.format(value)} (${percent}%)</span>
    </button>`;
  }).join("");
  if (rows.length > maxRows) {
    const category = type === "payment" ? "种支付方式" : "种油品";
    target.insertAdjacentHTML(
      "beforeend",
      `<button class="ranking-view-all text-button" type="button" data-chart-detail="${type}">查看全部 ${rows.length} ${category}</button>`,
    );
  }
}

function chartDetailFocusReturnTarget(trigger) {
  const fallback = trigger || document.activeElement;
  if (fallback && typeof fallback.closest === "function") {
    const panel = fallback.closest('.chart-panel[data-chart-detail], [role="button"][data-chart-detail]');
    if (panel) return panel;
  }
  return fallback;
}

function showChartDetail(type = "oil", index = null, trigger = null) {
  const wasOpen = chartDetailIsOpen();
  activeChartDetail = type;
  activeSegment = { type, index };
  if (!wasOpen) chartDetailTrigger = chartDetailFocusReturnTarget(trigger);
  document.body.classList.add("chart-detail-open");
  const drawer = el("chart-detail-drawer");
  const backdrop = el("chart-detail-backdrop");
  if (drawer) {
    drawer.classList.add("open");
    drawer.setAttribute("aria-hidden", "false");
  }
  if (backdrop) {
    backdrop.classList.add("open");
    backdrop.setAttribute("aria-hidden", "false");
  }
  if (latestSummary) renderSummary(latestSummary);
  setChartDetailBackgroundInert(true);
  const closeButton = el("chart-detail-close");
  if (closeButton) closeButton.focus();
}

function closeChartDetail() {
  document.body.classList.remove("chart-detail-open");
  setChartDetailBackgroundInert(false);
  const drawer = el("chart-detail-drawer");
  const backdrop = el("chart-detail-backdrop");
  if (drawer) {
    drawer.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
  }
  if (backdrop) {
    backdrop.classList.remove("open");
    backdrop.setAttribute("aria-hidden", "true");
  }
  activeSegment = { type: null, index: null };
  if (latestSummary) renderSummary(latestSummary);
  if (chartDetailTrigger && document.contains(chartDetailTrigger) && typeof chartDetailTrigger.focus === "function") chartDetailTrigger.focus();
  chartDetailTrigger = null;
}

function chartDetailIsOpen() {
  return document.body.classList.contains("chart-detail-open");
}

function chartDetailFocusableElements() {
  const drawer = el("chart-detail-drawer");
  if (!drawer) return [];
  return Array.from(drawer.querySelectorAll("button, input, select, textarea, [href], [tabindex]"))
    .filter((node) => !node.disabled && !node.hidden && !node.closest("[hidden]"));
}

function trapChartDetailFocus(event) {
  if (event.key !== "Tab" || !chartDetailIsOpen()) return;
  const elements = chartDetailFocusableElements();
  const drawer = el("chart-detail-drawer");
  if (!elements.length) {
    event.preventDefault();
    if (drawer) drawer.focus();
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

function chartDetailBackgroundSections() {
  const drawer = el("chart-detail-drawer");
  if (!drawer || !drawer.parentElement) return [];
  const sections = [];
  const sidebar = document.querySelector(".nav-drawer");
  if (sidebar) sections.push(sidebar);
  const workspace = document.querySelector(".workspace");
  if (!workspace) return sections;
  const backdrop = el("chart-detail-backdrop");
  Array.from(workspace.children).forEach((section) => {
    if (section === drawer.parentElement) {
      Array.from(section.children).forEach((child) => {
        if (child !== drawer && child !== backdrop) sections.push(child);
      });
      return;
    }
    sections.push(section);
  });
  return sections;
}

function setChartDetailBackgroundInert(inert) {
  chartDetailBackgroundSections().forEach((section) => {
    if (inert) {
      if (!section.hasAttribute("data-chart-detail-aria-hidden")) {
        section.setAttribute("data-chart-detail-aria-hidden", section.hasAttribute("aria-hidden") ? section.getAttribute("aria-hidden") : "__none__");
      }
      section.setAttribute("aria-hidden", "true");
      Array.from(section.querySelectorAll("button, input, select, textarea, [href], [tabindex]")).forEach((node) => {
        if (!node.hasAttribute("data-chart-detail-tabindex")) {
          node.setAttribute("data-chart-detail-tabindex", node.hasAttribute("tabindex") ? node.getAttribute("tabindex") : "__none__");
        }
        node.setAttribute("tabindex", "-1");
      });
      return;
    }
    Array.from(section.querySelectorAll("[data-chart-detail-tabindex]")).forEach((node) => {
      const saved = node.getAttribute("data-chart-detail-tabindex");
      if (saved === "__none__") node.removeAttribute("tabindex");
      else node.setAttribute("tabindex", saved);
      node.removeAttribute("data-chart-detail-tabindex");
    });
    const savedAria = section.getAttribute("data-chart-detail-aria-hidden");
    if (savedAria === "__none__") section.removeAttribute("aria-hidden");
    else if (savedAria != null) section.setAttribute("aria-hidden", savedAria);
    section.removeAttribute("data-chart-detail-aria-hidden");
  });
}

function chartDetailValue(row) {
  return Number(row.volume != null ? row.volume : (row.amount || 0));
}

function renderDetailMetricRow(row, index, total, isActive) {
  const value = chartDetailValue(row);
  const percent = total ? ((value / total) * 100).toFixed(2) : "0.00";
  const item = document.createElement("div");
  item.className = `detail-metric-row${isActive ? " active" : ""}`;
  if (isActive) item.setAttribute("aria-current", "true");
  const dot = document.createElement("i");
  dot.className = "detail-metric-dot";
  dot.style.background = palette[index % palette.length];
  dot.setAttribute("aria-hidden", "true");
  const name = document.createElement("strong");
  name.textContent = String(row.name || "未命名分类");
  const metric = document.createElement("span");
  metric.className = "detail-metric-value";
  const amount = document.createElement("span");
  amount.textContent = money.format(value);
  const detail = document.createElement("small");
  detail.textContent = `${Number(row.orders || 0)} 单 · ${percent}%`;
  metric.append(amount, detail);
  item.append(dot, name, metric);
  return item;
}

function renderSelectedDetail(row, index, total) {
  const value = chartDetailValue(row);
  const percent = total ? ((value / total) * 100).toFixed(2) : "0.00";
  const selectedDetail = document.createElement("section");
  selectedDetail.className = "selected-detail";
  const label = document.createElement("span");
  label.textContent = `当前选中：${String(row.name || "未命名分类")}`;
  const amount = document.createElement("strong");
  amount.textContent = money.format(value);
  const detail = document.createElement("small");
  detail.textContent = `${Number(row.orders || 0)} 单 · ${percent}%`;
  selectedDetail.append(label, amount, detail);
  return selectedDetail;
}

function renderChartDetail(type = activeChartDetail) {
  const target = el("chart-detail");
  if (!target || !latestSummary) return;
  const rows = type === "payment" ? latestSummary.payment_breakdown || [] : latestSummary.oil_breakdown || [];
  const title = el("chart-detail-title");
  const subtitle = el("chart-detail-subtitle");
  if (title) title.textContent = type === "payment" ? "支付方式明细" : "油品销量明细";
  const selected = activeSegment.type === type && activeSegment.index != null ? rows[activeSegment.index] : null;
  if (subtitle) subtitle.textContent = selected ? `当前选中：${selected.name}` : "全部分类";
  const total = rows.reduce((sum, row) => sum + chartDetailValue(row), 0);
  target.className = "detail-metrics";
  target.textContent = "";
  if (selected) target.appendChild(renderSelectedDetail(selected, activeSegment.index, total));
  const listHeading = document.createElement("h3");
  listHeading.className = "detail-section-heading";
  listHeading.textContent = type === "payment" ? "全部支付方式" : "全部油品";
  target.appendChild(listHeading);
  rows.forEach((row, index) => target.appendChild(renderDetailMetricRow(row, index, total, selected === row)));
}

function renderAlerts(summary) {
  const warnings = summary?.warnings?.length ? summary.warnings : ["等待订单明细上传"];
  const row = (text) => `<li><span class="alert-icon info">i</span><div><strong>${text}</strong><small>请核对订单明细与班报数据</small></div><time>现在</time></li>`;
  // 首页只保留最新 3 条，完整列表在「异常记录」子视图。
  if (el("warnings")) el("warnings").innerHTML = warnings.slice(0, 3).map(row).join("");
  if (el("alerts-detail")) el("alerts-detail").innerHTML = warnings.map(row).join("");
}

function renderReconciliation(checks, targetId = "reconciliation-list") {
  const target = el(targetId);
  if (!target) return;
  if (!checks?.length) {
    target.className = "reconciliation-list empty-state";
    target.innerHTML = "<strong>等待业务日数据</strong><span>上传订单明细、综合班报和手工补录后展示差异来源。</span>";
    return;
  }
  target.className = "reconciliation-list";
  target.innerHTML = checks.map((check) => {
    if (check.status === "matched") return `<div class="reconcile-row matched"><strong>${check.label}</strong><span>已对平</span></div>`;
    if (check.status === "difference") return `<div class="reconcile-row difference"><strong>${check.label}</strong><span>差异 ${money.format(check.difference)}</span></div>`;
    return `<div class="reconcile-row pending"><strong>${check.label}</strong><span>${check.message || "待补录或待确认"}</span></div>`;
  }).join("");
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
  target.textContent = "";
  if (!rows.length) {
    analyticsSetState(target, "analytics-trend-chart", "empty-state", "暂无趋势", "导入订单明细后显示");
    return;
  }
  target.className = "analytics-trend-chart";
  target.setAttribute("role", "img");
  target.setAttribute("aria-label", `${meta.label}最近业务日柱状图，单位${meta.unit}`);
  target.dataset.metric = key;
  const values = rows.map((row) => Number(row[key] || 0));
  const maximum = Math.max(...values, 1);
  const minimum = Math.min(...values);
  const average = values.reduce((total, value) => total + value, 0) / values.length;
  const unit = analyticsNode("span", "analytics-chart-unit", `单位：${meta.unit}`);
  const averageLabel = analyticsNode("span", "analytics-chart-average-label", `日均 ${money.format(average)} ${meta.unit}`);
  const plot = analyticsNode("div", "analytics-trend-plot");
  const yAxis = analyticsNode("div", "analytics-y-axis");
  [maximum, maximum * 0.75, maximum * 0.5, maximum * 0.25, 0].forEach((value) => {
    yAxis.appendChild(analyticsNode("span", "", money.format(value)));
  });
  const averageLine = analyticsNode("div", "analytics-average-line");
  averageLine.style.bottom = `${Math.max(4, Math.min(96, (average / maximum) * 100))}%`;
  plot.append(yAxis, averageLine);
  const maxValue = Math.max(...rows.map((row) => Number(row[key] || 0)), 1);
  const chart = analyticsNode("div", "analytics-bar-series");
  rows.forEach((row) => {
    const value = Number(row[key] || 0);
    const item = analyticsNode("div", "analytics-bar-item");
    const bar = analyticsNode("button", "analytics-bar");
    bar.type = "button";
    bar.dataset.analyticsTrendDate = row.business_date;
    bar.classList.toggle("selected", row.business_date === analyticsSelectedTrendDate);
    bar.setAttribute("aria-pressed", row.business_date === analyticsSelectedTrendDate ? "true" : "false");
    bar.style.height = `${Math.max(value > 0 ? 10 : 2, Math.round((value / maxValue) * 100))}%`;
    bar.title = `${analyticsShortDate(row.business_date)}：${money.format(value)} ${meta.unit}，点击查看当日统计`;
    bar.setAttribute("aria-label", bar.title);
    const tooltip = analyticsNode("span", "analytics-chart-tooltip", `${money.format(value)} ${meta.unit}`);
    bar.appendChild(tooltip);
    const markerText = value === maximum ? "最高" : (value === minimum ? "最低" : "");
    const marker = analyticsNode("span", `analytics-extreme-marker${value === maximum ? " high" : " low"}`, markerText);
    if (!markerText) marker.hidden = true;
    bar.append(marker, tooltip);
    item.append(bar, analyticsNode("small", "", analyticsShortDate(row.business_date)));
    chart.appendChild(item);
  });
  plot.appendChild(chart);
  target.append(unit, averageLabel, plot);
}

function renderAnalyticsTrendSelection(businessDate) {
  const target = el("analytics-trend-selection");
  if (!target) return;
  const rows = analyticsOverviewPayload && Array.isArray(analyticsOverviewPayload.daily_series)
    ? analyticsOverviewPayload.daily_series
    : [];
  const row = rows.find((item) => item.business_date === businessDate);
  target.textContent = "";
  if (!row) {
    target.textContent = "点击柱状图查看该业务日统计";
    return;
  }
  target.append(
    analyticsNode("strong", "", row.business_date),
    analyticsNode("span", "", `实收 ${analyticsFactText(row.paid_amount, "元", false)}`),
    analyticsNode("span", "", `销量 ${analyticsFactText(row.volume_liters, "升", false)}`),
    analyticsNode("span", "", `订单 ${analyticsFactText(row.fuel_order_count, "笔", false)}`),
  );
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
  target.textContent = "";
  if (!source.length || total <= 0) {
    analyticsSetState(target, "analytics-large-donut", "empty-state", "暂无数据", "当前业务日没有可展示的记录");
    return;
  }
  target.className = "analytics-large-donut";
  const figure = analyticsNode("div", "analytics-donut-figure");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 200 200");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `总计 ${money.format(total)} ${unit} 的构成环形图`);
  const radius = 78;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  source.forEach((row, index) => {
    const value = Number(row[valueKey] || 0);
    const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    const length = total ? value / total * circumference : 0;
    circle.setAttribute("cx", "100");
    circle.setAttribute("cy", "100");
    circle.setAttribute("r", String(radius));
    circle.setAttribute("fill", "none");
    circle.setAttribute("stroke", palette[index % palette.length]);
    circle.setAttribute("stroke-width", "34");
    circle.setAttribute("stroke-dasharray", `${Math.max(0, length - 1)} ${circumference}`);
    circle.setAttribute("stroke-dashoffset", String(-offset));
    circle.setAttribute("transform", "rotate(-90 100 100)");
    offset += length;
    svg.appendChild(circle);
  });
  const center = analyticsNode("div", "analytics-donut-center");
  center.append(analyticsNode("strong", "", money.format(total)), analyticsNode("span", "", unit));
  figure.append(svg, center);
  const legend = analyticsNode("div", "analytics-donut-legend");
  source.forEach((row, index) => {
    const value = Number(row[valueKey] || 0);
    const item = analyticsNode("div", "analytics-donut-legend-row");
    const dot = analyticsNode("i", "analytics-donut-dot");
    dot.style.backgroundColor = palette[index % palette.length];
    const primaryText = `${money.format(value)} ${unit}`;
    const secondaryText = secondaryKey ? ` · ${money.format(Number(row[secondaryKey] || 0))} ${secondaryUnit}` : "";
    item.append(dot, analyticsNode("strong", "", row.name || "未标记"), analyticsNode("span", "", `${primaryText}${secondaryText} · ${Number(row.orders || 0)} 单`), analyticsNode("b", "", `${(value / total * 100).toFixed(1)}%`));
    legend.appendChild(item);
  });
  target.append(figure, legend);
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
  const quality = payload.data_quality || {};
  const summary = payload.current_day_summary || {};
  const currentDate = payload.current_business_date || quality.cutoff || "—";
  if (el("analytics-current-date")) el("analytics-current-date").textContent = currentDate;
  const values = {
    "analytics-today-revenue-value": analyticsFactText(summary.paid_amount, "元", true),
    "analytics-today-volume-value": analyticsFactText(summary.volume_liters, "升", false),
    "analytics-today-orders-value": analyticsFactText(summary.fuel_order_count, "笔", false),
    "analytics-today-recharge-value": analyticsFactText(summary.recharge_amount, "元", true),
  };
  Object.keys(values).forEach((id) => { if (el(id)) el(id).textContent = values[id]; });
  renderAnalyticsEfficiency(el("analytics-today-efficiency"), summary, payload.current_business_date ? 1 : 0);
  renderAnalyticsRevenueMix(summary);
  const breakdowns = payload.fact_breakdowns || {};
  const oilTotal = (breakdowns.oil || []).reduce((sum, row) => sum + Number(row.volume_liters || 0), 0);
  const paymentTotal = (breakdowns.payment || []).reduce((sum, row) => sum + Number(row.paid_amount || 0), 0);
  if (el("analytics-oil-total")) el("analytics-oil-total").textContent = `${money.format(oilTotal)} 升`;
  if (el("analytics-payment-total")) el("analytics-payment-total").textContent = `${money.format(paymentTotal)} 元`;
  renderAnalyticsDonut(el("analytics-oil-breakdown"), breakdowns.oil, "volume_liters", "升", "paid_amount", "元");
  renderAnalyticsDonut(el("analytics-payment-chart"), breakdowns.payment, "paid_amount", "元");
}

function renderAnalyticsRollingOverview(payload) {
  const target = el("analytics-rolling-kpis");
  if (!target) return;
  const summary = payload.rolling_30_summary || {};
  const comparison = payload.rolling_30_comparison || {};
  const dates = Array.isArray(payload.rolling_30_business_dates) ? payload.rolling_30_business_dates : [];
  if (el("analytics-rolling-note")) el("analytics-rolling-note").textContent = `${dates.length} 个有订单业务日`;
  target.textContent = "";
  if (!dates.length) {
    analyticsSetState(target, "analytics-rolling-kpi-grid", "empty-state", "最近 30 日暂无数据", "有订单的业务日会显示在这里");
    renderAnalyticsEfficiency(el("analytics-rolling-efficiency"), null, 0);
    return;
  }
  target.className = "analytics-rolling-kpi-grid";
  [
    ["实收金额", "paid_amount", "元", true],
    ["油品销量", "volume_liters", "升", false],
    ["油品订单", "fuel_order_count", "笔", false],
  ].forEach(([label, key, unit, compact]) => {
    const card = analyticsNode("article", "analytics-rolling-kpi");
    const change = analyticsNode("small", "analytics-rolling-change", analyticsChangeText(comparison[key]));
    const relative = comparison[key] && comparison[key].relative_change;
    if (Number(relative) > 0) change.classList.add("up");
    if (Number(relative) < 0) change.classList.add("down");
    card.append(analyticsNode("span", "", label), analyticsNode("strong", "", analyticsFactText(summary[key], unit, compact)), change);
    target.appendChild(card);
  });
  renderAnalyticsEfficiency(el("analytics-rolling-efficiency"), summary, dates.length);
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
  target.textContent = "";
  if (!row) {
    target.textContent = "点击月份查看该月统计；断点表示该月没有业务数据";
    return;
  }
  target.append(
    analyticsNode("strong", "", row.month),
    analyticsNode("span", "", `实收 ${analyticsFactText(row.paid_amount, "元", true)}`),
    analyticsNode("span", "", `销量 ${analyticsFactText(row.volume_liters, "升", false)}`),
    analyticsNode("span", "", `订单 ${analyticsFactText(row.fuel_order_count, "笔", false)}`),
    analyticsNode("span", "", `${Number(row.business_day_count || 0)} 个业务日`),
  );
}

function renderAnalyticsMonthlyTrend(payload) {
  const target = el("analytics-monthly-chart");
  if (!target) return;
  const rows = Array.isArray(payload.monthly_series) ? payload.monthly_series : [];
  const valid = rows.filter((row) => row.has_data && Number.isFinite(Number(row[analyticsMonthlyMetric])));
  const meta = ANALYTICS_TREND_METRICS[analyticsMonthlyMetric] || ANALYTICS_TREND_METRICS.paid_amount;
  target.textContent = "";
  if (!valid.length) {
    analyticsSetState(target, "analytics-monthly-chart", "empty-state", "暂无月度趋势", "有订单月份会显示在这里");
    renderAnalyticsMonthlySelection("");
    return;
  }
  target.className = "analytics-monthly-chart";
  target.dataset.metric = analyticsMonthlyMetric;
  const maximum = Math.max(...valid.map((row) => Number(row[analyticsMonthlyMetric])), 1);
  const chart = analyticsNode("div", "analytics-monthly-plot");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 1100 270");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `最近 12 个月${meta.label}趋势，单位${meta.unit}`);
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
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("d", path.trim());
  line.setAttribute("class", "analytics-monthly-line");
  svg.appendChild(line);
  points.forEach((point) => {
    if (point.y === null) return;
    const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    dot.setAttribute("cx", point.x.toFixed(1));
    dot.setAttribute("cy", point.y.toFixed(1));
    dot.setAttribute("r", point.row.month === analyticsSelectedMonth ? "7" : "5");
    dot.setAttribute("class", point.row.month === analyticsSelectedMonth ? "analytics-monthly-dot selected" : "analytics-monthly-dot");
    svg.appendChild(dot);
  });
  chart.appendChild(svg);
  const labels = analyticsNode("div", "analytics-monthly-labels");
  points.forEach((point) => {
    const button = analyticsNode("button", point.row.has_data ? "" : "missing", analyticsMonthLabel(point.row.month));
    button.type = "button";
    button.dataset.analyticsMonth = point.row.month;
    button.disabled = !point.row.has_data;
    button.setAttribute("aria-pressed", point.row.month === analyticsSelectedMonth ? "true" : "false");
    if (point.row.has_data) button.title = `${point.row.month}：${money.format(Number(point.row[analyticsMonthlyMetric]))} ${meta.unit}`;
    labels.appendChild(button);
  });
  target.append(analyticsNode("span", "analytics-chart-unit", `单位：${meta.unit}`), chart, labels);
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
  if (el("analytics-quality-status")) el("analytics-quality-status").textContent = "正在加载…";
  if (el("analytics-scope-text")) el("analytics-scope-text").textContent = "分析范围：正在读取";
  if (el("analytics-scope-status")) el("analytics-scope-status").textContent = "正在加载";
  ["analytics-today-revenue-value", "analytics-today-volume-value", "analytics-today-orders-value", "analytics-today-recharge-value", "analytics-revenue-total", "analytics-oil-total", "analytics-payment-total"].forEach((id) => {
    if (el(id)) el(id).textContent = "—";
  });
  analyticsSetState(el("analytics-today-efficiency"), "analytics-efficiency-grid", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-revenue-mix"), "analytics-revenue-mix", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-rolling-kpis"), "analytics-rolling-kpi-grid", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-rolling-efficiency"), "analytics-efficiency-grid", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-quality-bar"), "analytics-quality-bar", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-summary-grid"), "analytics-summary-grid", "empty-state", "正在加载", "");
  analyticsSetState(el("analytics-comparison"), "analytics-comparison-grid", "empty-state", "正在加载", "");
  if (el("analytics-attention-facts")) el("analytics-attention-facts").textContent = "";
  if (el("analytics-customer-metrics")) el("analytics-customer-metrics").textContent = "";
  if (el("analytics-trend-selection")) el("analytics-trend-selection").textContent = "点击柱状图查看该业务日统计";
  if (el("analytics-monthly-selection")) el("analytics-monthly-selection").textContent = "点击月份查看该月统计";
  renderCustomerActionTabs(null);
}

function renderAnalyticsOverviewError(error) {
  if (el("analytics-quality-status")) el("analytics-quality-status").textContent = "加载失败";
  if (el("analytics-scope-status")) el("analytics-scope-status").textContent = "加载失败";
  analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-rolling-kpis"), "analytics-rolling-kpi-grid", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "加载失败", "请点击重试");
  analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "加载失败", "请点击重试");
  const bar = el("analytics-quality-bar");
  if (bar) {
    analyticsSetState(bar, "analytics-quality-bar", "empty-state", "经营分析加载失败", friendlyErrorMessage(error));
    bar.appendChild(analyticsRetryButton("overview"));
  }
}

function renderAnalyticsQuality(payload) {
  const quality = payload.data_quality || {};
  const bar = el("analytics-quality-bar");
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
    if (bar) analyticsSetState(bar, "analytics-quality-bar", "empty-state", "暂无订单业务日", "导入订单明细后生成经营分析。");
    return;
  }
  if (el("analytics-quality-status")) {
    el("analytics-quality-status").textContent = "订单数据";
  }
  if (bar) {
    bar.className = "analytics-quality-bar";
    bar.textContent = "";
  }
  const items = [
    ["截止业务日", quality.cutoff || "—"],
    ["纳入统计业务日", `${quality.confirmed_day_count} 天`],
    ["统计口径", "有订单即纳入"],
    ["近期自然日跨度", `${Number(quality.recent_natural_span_days || 0)} 天`],
    ["近期缺失业务日", `${Number(quality.recent_missing_count || 0)} 天`],
    ["客户识别覆盖率", quality.identified_coverage_rate == null ? "—" : `${(Number(quality.identified_coverage_rate) * 100).toFixed(2)}%`],
  ];
  if (bar) {
    items.forEach(([label, value]) => {
      const chip = analyticsNode("div", "analytics-quality-item");
      chip.append(analyticsNode("span", "analytics-quality-label", label), analyticsNode("strong", "", value));
      bar.appendChild(chip);
    });
    const missing = Array.isArray(quality.recent_missing_dates) ? quality.recent_missing_dates : [];
    if (missing.length) bar.appendChild(analyticsNode("p", "analytics-quality-missing", `近期缺失日期：${missing.join("、")}`));
    if (!quality.sample_sufficient) {
      bar.appendChild(analyticsNode("p", "analytics-sample-warning", "少于 14 个有订单业务日，暂不计算区间环比和流失客户。"));
    }
  }
  const attention = el("analytics-attention-facts");
  if (attention) {
    attention.textContent = "";
    [
      ["统计范围", "有订单即纳入", ""],
      ["近期缺失业务日", Number(quality.recent_missing_count || 0), "天"],
      ["区间对比", quality.sample_sufficient ? "可用" : "数据不足", ""],
    ].forEach(([label, value, unit]) => {
      const row = analyticsNode("div", "analytics-attention-row");
      row.append(analyticsNode("span", "", label), analyticsNode("strong", "", `${value}${unit}`));
      if ((typeof value === "number" && value > 0) || value === "数据不足") row.classList.add("warning");
      attention.appendChild(row);
    });
  }
}

function renderAnalyticsSummary(payload) {
  const grid = el("analytics-summary-grid");
  const quality = payload.data_quality || {};
  if (!quality.confirmed_day_count) {
    if (grid) analyticsSetState(grid, "analytics-summary-grid", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-trend-chart"), "analytics-trend-chart", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-oil-breakdown"), "analytics-large-donut", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-payment-chart"), "analytics-large-donut", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-monthly-chart"), "analytics-monthly-chart", "empty-state", "暂无数据", "请先导入订单明细");
    analyticsSetState(el("analytics-rolling-kpis"), "analytics-rolling-kpi-grid", "empty-state", "暂无数据", "请先导入订单明细");
    if (el("analytics-current-date")) el("analytics-current-date").textContent = quality.cutoff || "—";
    return;
  }
  renderAnalyticsToday(payload);
  renderAnalyticsRollingOverview(payload);
  renderAnalyticsMonthlyTrend(payload);
  const recentDates = quality.recent_dates || [];
  if (el("analytics-summary-note")) {
    el("analytics-summary-note").textContent = `最近 ${recentDates.length} 个有订单业务日${quality.sample_sufficient ? "" : " · 样本不足，仅供观察"}`;
  }
  const summary = payload.recent_summary || {};
  const currentDate = payload.current_business_date || quality.cutoff || "—";
  if (el("analytics-current-date")) el("analytics-current-date").textContent = currentDate;
  if (el("analytics-structure-date")) el("analytics-structure-date").textContent = `${currentDate} 数据`;
  if (el("analytics-revenue-value")) el("analytics-revenue-value").textContent = analyticsFactText(summary.paid_amount, "元", true);
  if (el("analytics-volume-value")) el("analytics-volume-value").textContent = analyticsFactText(summary.volume_liters, "升", false);
  if (el("analytics-orders-value")) el("analytics-orders-value").textContent = analyticsFactText(summary.fuel_order_count, "笔", false);
  if (el("analytics-customers-value")) el("analytics-customers-value").textContent = analyticsFactText((payload.customer_metrics || {}).annual_unique, "位", false);

  renderAnalyticsTrend(el("analytics-trend-chart"), payload.daily_series, analyticsActiveMetric);
  renderAnalyticsTrendSelection(analyticsSelectedTrendDate);

  if (grid) {
    const keys = ["paid_amount", "fuel_paid_amount", "recharge_amount", "store_amount", "discount_amount", "average_ticket"];
    grid.className = "analytics-summary-grid";
    grid.textContent = "";
    keys.forEach((key) => {
      const meta = ANALYTICS_METRIC_LABELS[key];
      const card = analyticsNode("div", "analytics-summary-item");
      card.append(analyticsNode("span", "analytics-summary-label", meta.label), analyticsNode("strong", "", analyticsMetricText(key, summary[key])));
      grid.appendChild(card);
    });
  }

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
  const target = el("analytics-comparison");
  if (!target) return;
  const quality = payload.data_quality || {};
  const comparison = payload.comparison || {};
  if (el("analytics-comparison-note")) {
    el("analytics-comparison-note").textContent = `最近 ${(quality.recent_dates || []).length} 个 vs 此前 ${(quality.previous_dates || []).length} 个有订单业务日`;
  }
  if (!quality.sample_sufficient) {
    analyticsSetState(target, "analytics-comparison-grid", "empty-state", "暂不计算区间对比", "至少需要 14 个有订单业务日。");
    return;
  }
  const keys = Object.keys(ANALYTICS_METRIC_LABELS).filter((key) => comparison[key]);
  if (!keys.length) {
    analyticsSetState(target, "analytics-comparison-grid", "empty-state", "暂无可对比数据", "需要至少一个有订单业务日。");
    return;
  }
  target.className = "analytics-comparison-grid";
  target.textContent = "";
  keys.forEach((key) => {
    const meta = ANALYTICS_METRIC_LABELS[key];
    const change = comparison[key] || {};
    const row = analyticsNode("div", "analytics-comparison-row");
    row.appendChild(analyticsNode("strong", "analytics-comparison-label", meta.label));
    row.appendChild(analyticsNode("span", "", `本期 ${analyticsMetricText(key, change.recent)}`));
    row.appendChild(analyticsNode("span", "", `前期 ${analyticsMetricText(key, change.previous)}`));
    let changeText = "—";
    if (change.absolute_change !== null && change.absolute_change !== undefined) {
      const absolute = key === "discount_rate" ? `${(Number(change.absolute_change) * 100).toFixed(2)} 个百分点` : `${money.format(Number(change.absolute_change))} ${meta.unit}`.trim();
      const relative = change.relative_change === null || change.relative_change === undefined ? "" : `（${(Number(change.relative_change) * 100).toFixed(2)}%）`;
      changeText = `${Number(change.absolute_change) > 0 ? "+" : ""}${absolute}${relative}`;
    }
    const changeNode = analyticsNode("span", "analytics-comparison-change", changeText);
    if (Number(change.absolute_change) > 0) changeNode.classList.add("up");
    if (Number(change.absolute_change) < 0) changeNode.classList.add("down");
    row.appendChild(changeNode);
    target.appendChild(row);
  });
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
  target.textContent = "";
  PetrolAnalyticsUI.ACTIONS.forEach((definition) => {
    const info = (summary || {})[definition.key] || {};
    const active = analyticsV2.actionType === definition.key;
    const button = analyticsNode("button", `customer-action-tab${active ? " active" : ""}${info.available === false ? " unavailable" : ""}`);
    button.type = "button";
    button.dataset.customerAction = definition.key;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", active ? "true" : "false");
    button.append(analyticsNode("strong", "", definition.label), analyticsNode("span", "", info.available === false ? "暂不可判断" : `${Number(info.recommended_count || 0)} 位`));
    target.appendChild(button);
  });
  const selected = (summary || {})[analyticsV2.actionType] || {};
  const intro = el("customer-action-intro");
  if (intro) {
    intro.textContent = "";
    intro.append(analyticsNode("strong", "", selected.goal || ""), analyticsNode("span", "", selected.available === false ? selected.message : `从 ${Number(selected.candidate_count || 0)} 位候选中，优先推荐 ${Number(selected.recommended_count || 0)} 位。`));
  }
  if (el("customer-action-rule")) el("customer-action-rule").textContent = selected.rule || "";
}

function renderAnalyticsTemporary(payload) {
  const target = el("analytics-temporary");
  const card = el("analytics-temporary-card");
  if (!target) return;
  const observation = payload.temporary_observations || {};
  const dates = Array.isArray(observation.dates) ? observation.dates : [];
  if (!dates.length) {
    if (card) card.hidden = true;
    return;
  }
  if (card) card.hidden = false;
  target.className = "analytics-temporary";
  target.textContent = "";
  target.appendChild(analyticsNode("p", "analytics-temporary-message", observation.message || ""));
  const metrics = analyticsNode("div", "analytics-temporary-metrics");
  [
    ["业务日", dates.join("、")],
    ["油品实收", analyticsMetricText("fuel_paid_amount", observation.fuel_paid_amount)],
    ["油品订单数", analyticsMetricText("fuel_order_count", observation.fuel_order_count)],
    ["加油量", analyticsMetricText("volume_liters", observation.volume_liters)],
    ["充值金额", analyticsMetricText("recharge_amount", observation.recharge_amount)],
  ].forEach(([label, value]) => {
    const item = analyticsNode("div", "analytics-temporary-item");
    item.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
    metrics.appendChild(item);
  });
  target.appendChild(metrics);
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
  const summary = intelligence.action_summary || {};
  renderCustomerActionTabs(summary);
  const followUpCount = Object.values(summary).reduce((total, item) => total + (item.available === false ? 0 : Number(item.recommended_count || 0)), 0);
  const facts = el("customer-overview-facts");
  if (facts) {
    facts.textContent = "";
    [["观察窗口", `${Number(model.action_window_business_days || 0)} 个业务日`], ["本周建议跟进", `${followUpCount} 位`], ["可促进复购", `${Number(summary.repurchase?.recommended_count || 0)} 位`], ["重点维护", `${Number(summary.maintain?.recommended_count || 0)} 位`], ["流失判断", summary.churn?.available === false ? "暂不可判断" : `${Number(summary.churn?.recommended_count || 0)} 位`]].forEach(([label, value]) => {
      const item = analyticsNode("div", "customer-overview-fact"); item.append(analyticsNode("span", "", label), analyticsNode("strong", "", value)); facts.appendChild(item);
    });
  }
  if (el("customer-sample-note")) el("customer-sample-note").textContent = `最近 ${Number(model.action_window_business_days || 0)} 个有订单业务日：${model.action_window_from || "—"} 至 ${model.action_window_to || "—"}。${model.sample_message || ""}`;
  const platformEntry = el("customer-platform-entry");
  if (platformEntry) { const count = platformEntry.querySelector("strong"); if (count) count.textContent = String(Number(intelligence.platform_account_count || 0)); }
}

function renderAnalyticsCustomerListMessage(title, note) {
  const list = el("analytics-customer-list");
  if (!list) return;
  list.textContent = "";
  const card = analyticsNode("div", "analytics-customer-empty empty-state");
  card.append(analyticsNode("strong", "", title), analyticsNode("span", "", note || ""));
  list.appendChild(card);
}

function renderAnalyticsCustomersLoading() {
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "正在加载客户名单…";
  renderAnalyticsCustomerListMessage("正在加载", "客户名单读取中。");
  const detail = el("customer-detail-content");
  if (detail) { detail.textContent = ""; detail.append(analyticsNode("div", "analytics-customer-empty empty-state", "正在读取客户详情…")); }
}

function renderAnalyticsCustomersError(error) {
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "客户名单加载失败";
  const list = el("analytics-customer-list");
  if (list) {
    renderAnalyticsCustomerListMessage("客户名单加载失败", friendlyErrorMessage(error));
    const card = list.firstElementChild;
    if (card) card.appendChild(analyticsRetryButton("customers"));
  }
}

function customerSummaryMetric(label, value) {
  const item = analyticsNode("div", "analytics-customer-summary-metric");
  item.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
  return item;
}

function updateCustomerDetailNavigation(items) {
  const index = items.findIndex((item) => String(item.customer_id) === String(analyticsV2.selectedCustomerId));
  if (el("customer-detail-position")) el("customer-detail-position").textContent = index >= 0 ? `${index + 1} / ${items.length}` : `— / ${items.length || "—"}`;
  if (el("customer-previous")) el("customer-previous").disabled = index <= 0;
  if (el("customer-next")) el("customer-next").disabled = index < 0 || index >= items.length - 1;
  const workspace = el("customer-master-detail");
  if (workspace) workspace.classList.toggle("mobile-detail-open", analyticsV2.mobileDetailOpen);
}

function renderAnalyticsCustomers(payload) {
  const list = el("analytics-customer-list");
  if (!list) return;
  const items = Array.isArray(payload.items) ? payload.items : [];
  const total = payload.total == null ? items.length : Number(payload.total || 0);
  analyticsCustomersPayload = payload;
  const viewLabel = payload.summary?.label || PetrolAnalyticsUI.actionLabel(analyticsV2.actionType);
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = payload.summary?.available === false ? "暂不可判断" : `${viewLabel} ${total} 位`;
  list.textContent = "";
  if (payload.summary?.available === false) {
    renderAnalyticsCustomerListMessage("当前还不能可靠判断", payload.summary.message || "历史数据不足。");
  } else if (!items.length) {
    renderAnalyticsCustomerListMessage("本周暂无建议跟进客户", "随着业务日数据增加，名单会自动更新。");
  } else {
    items.forEach((item, index) => {
      const selected = analyticsV2.selectedCustomerId === item.customer_id;
      const button = analyticsNode("button", `customer-nav-item${selected ? " selected" : ""}`);
      button.type = "button"; button.dataset.analyticsCustomerId = item.customer_id;
      button.setAttribute("role", "option"); button.setAttribute("aria-selected", selected ? "true" : "false");
      const top = analyticsNode("span", "customer-nav-top");
      top.append(analyticsNode("b", "", `${index + 1}. ${item.customer_id}`), analyticsNode("small", "", analyticsV2.viewedCustomerIds[item.customer_id] ? "✓ 已查看" : `${index + 1} / ${items.length}`));
      button.appendChild(top);
      if (item.action_type === "repurchase") button.appendChild(analyticsNode("span", "customer-nav-fact", `首次 ${item.first_business_date || "—"} · ${money.format(Number(item.max_order_amount || 0))} 元`));
      else if (item.action_type === "churn") button.appendChild(analyticsNode("span", "customer-nav-fact", `已 ${Number(item.recency_days || 0)} 天未到站 · 历史 ${money.format(Number(item.fuel_paid_amount || 0))} 元`));
      else button.appendChild(analyticsNode("span", "customer-nav-fact", `${Number(item.active_days || 0)} 个活跃日 · ${money.format(Number(item.fuel_paid_amount || 0))} 元`));
      list.appendChild(button);
    });
  }
  updateCustomerDetailNavigation(items);
}

function loadAnalyticsCustomers() {
  renderAnalyticsCustomersLoading();
  const scope = analyticsBeginScope("customers");
  fetchJson(`/api/analytics/customer-actions?${PetrolAnalyticsUI.buildActionQuery(analyticsV2)}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "customers", scope.token)) return;
      const items = Array.isArray(payload.items) ? payload.items : [];
      if (items.length && !items.some((item) => String(item.customer_id) === String(analyticsV2.selectedCustomerId))) {
        PetrolAnalyticsUI.selectCustomer(analyticsV2, items[0].customer_id);
        analyticsV2.mobileDetailOpen = false;
      }
      renderAnalyticsCustomers(payload);
      if (items.length) loadAnalyticsCustomerDetail(analyticsV2.selectedCustomerId);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "customers", scope.token)) return;
      renderAnalyticsCustomersError(error);
    });
}

function renderCustomerLookupRows(target, items, emptyMessage) {
  target.textContent = "";
  if (!items.length) {
    const empty = analyticsNode("div", "analytics-customer-empty empty-state");
    empty.append(analyticsNode("strong", "", emptyMessage)); target.appendChild(empty); return;
  }
  items.forEach((item) => {
    const row = analyticsNode("article", "analytics-customer-row");
    const summary = analyticsNode("div", "analytics-customer-row-summary");
    const identity = analyticsNode("div", "analytics-customer-identity");
    identity.append(analyticsNode("strong", "", item.customer_id), analyticsNode("span", "", item.phone || "手机号未记录"));
    const reason = analyticsNode("div", "analytics-action-reason", item.reason || item.rfm_reason || "定向查询结果");
    const metrics = analyticsNode("div", "analytics-customer-row-metrics");
    metrics.append(customerSummaryMetric("订单", `${Number(item.orders || 0)} 笔`), customerSummaryMetric("累计实收", `${money.format(Number(item.fuel_paid_amount || 0))} 元`), customerSummaryMetric("最近消费", item.last_business_date || "—"));
    const button = analyticsNode("button", "analytics-customer-detail-toggle", "查看详情"); button.type = "button"; button.dataset.analyticsCustomerId = item.customer_id;
    summary.append(identity, reason, metrics, button);
    const detail = analyticsNode("div", "analytics-customer-inline-detail"); detail.dataset.analyticsCustomerDetail = item.customer_id; detail.hidden = true;
    row.append(summary, detail); target.appendChild(row);
  });
}

function loadCustomerLookup() {
  const target = el("customer-lookup-results");
  if (!target || !analyticsV2.searchQuery) { if (el("customer-lookup-status")) el("customer-lookup-status").textContent = "请输入查询内容。"; return; }
  const token = PetrolAnalyticsUI.beginRequest(analyticsV2, "search");
  fetchJson(`/api/analytics/customer-search?${PetrolAnalyticsUI.buildSearchQuery(analyticsV2)}`).then((payload) => {
    if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "search", token)) return;
    if (el("customer-lookup-status")) el("customer-lookup-status").textContent = `找到 ${Number(payload.total || 0)} 位，最多显示 20 位`;
    renderCustomerLookupRows(target, payload.items || [], "没有找到匹配客户");
  }).catch((error) => { if (el("customer-lookup-status")) el("customer-lookup-status").textContent = friendlyErrorMessage(error); });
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
    const summary = payload.customer_intelligence?.action_summary || {};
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
    PetrolAnalyticsUI.setSearch(analyticsV2, el("customer-lookup-input").value);
    loadCustomerLookup();
  });
  const moveCustomer = (direction) => {
    const items = analyticsCustomersPayload?.items || [];
    const next = PetrolAnalyticsUI.adjacentCustomerId(items, analyticsV2.selectedCustomerId, direction);
    if (next && next !== analyticsV2.selectedCustomerId) selectAnalyticsCustomer(next);
  };
  if (el("customer-previous")) el("customer-previous").addEventListener("click", () => moveCustomer(-1));
  if (el("customer-next")) el("customer-next").addEventListener("click", () => moveCustomer(1));
  if (el("customer-mobile-back")) el("customer-mobile-back").addEventListener("click", () => {
    analyticsV2.mobileDetailOpen = false;
    updateCustomerDetailNavigation(analyticsCustomersPayload?.items || []);
  });
  const customerList = el("analytics-customer-list");
  if (customerList) customerList.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault(); moveCustomer(event.key === "ArrowUp" ? -1 : 1);
  });
}

// ----- 客户卡片内联详情 -----
function analyticsDetailTarget(customerId) {
  if (analyticsCustomersPayload && (analyticsCustomersPayload.items || []).some((item) => String(item.customer_id) === String(customerId || ""))) return el("customer-detail-content");
  return Array.from(document.querySelectorAll("[data-analytics-customer-detail]"))
    .find((node) => node.dataset.analyticsCustomerDetail === String(customerId || "")) || null;
}

function renderAnalyticsDetailLoading(customerId) {
  const body = analyticsDetailTarget(customerId);
  if (!body) return;
  body.hidden = false;
  body.textContent = "";
  body.append(analyticsNode("strong", "", "正在加载客户详情"), analyticsNode("p", "field-hint", "读取该客户的消费、偏好与标签依据。"));
}

function analyticsDetailRow(label, value) {
  const row = analyticsNode("div", "analytics-detail-row");
  row.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
  return row;
}

function renderAnalyticsCustomerDetail(detail) {
  const body = analyticsDetailTarget(detail.customer_id);
  if (!body) return;
  body.hidden = false;
  body.textContent = "";

  const conclusion = analyticsNode("section", "analytics-detail-conclusion");
  conclusion.append(
    analyticsNode("i", "analytics-segment-chip", detail.account_type === "platform" ? "疑似平台账户" : (detail.action_label || detail.rfm_segment_label || "客户详情")),
    analyticsNode("strong", "", detail.suggested_action || detail.rfm?.code || "平台账户不参与 RFM"),
    analyticsNode("p", "", detail.account_type === "platform" ? (detail.platform_signals || []).join("；") : (detail.action_reason || detail.rfm_reason || "暂无分析依据")),
  );
  body.appendChild(conclusion);

  const rfm = detail.rfm;
  if (rfm && rfm.code) {
    const rfmSection = analyticsNode("section", "analytics-detail-rfm-grid");
    [["R", rfm.r, "最近消费", `${Number((detail.customer_intelligence || {}).recency_days || 0)} 天前`], ["F", rfm.f, "消费频率", `${Number(detail.orders || 0)} 笔`], ["M", rfm.m, "消费金额", `${money.format(Number(detail.fuel_paid_amount || 0))} 元`]].forEach(([key, score, label, fact]) => {
      const card = analyticsNode("div", "analytics-detail-rfm-card");
      card.append(analyticsNode("strong", "", `${key}${score}`), analyticsNode("span", "", label), analyticsNode("small", "", fact));
      rfmSection.appendChild(card);
    });
    body.appendChild(rfmSection);
  }

  const identitySection = analyticsNode("details", "analytics-detail-section");
  identitySection.appendChild(analyticsNode("summary", "", "联系与车辆"));
  identitySection.append(
    analyticsDetailRow("客户编号", detail.customer_id || "—"),
    analyticsDetailRow("手机号", detail.phone || "—"),
    analyticsDetailRow("加油卡号", detail.card || "—"),
    analyticsDetailRow("车牌号", detail.plate || "—"),
  );
  body.appendChild(identitySection);

  const statsSection = analyticsNode("section", "analytics-detail-section");
  statsSection.appendChild(analyticsNode("h3", "", "消费统计"));
  statsSection.append(
    analyticsDetailRow("最近消费业务日", detail.last_business_date || "—"),
    analyticsDetailRow("首次消费业务日", detail.first_business_date || "—"),
    analyticsDetailRow("活跃业务日数", `${Number(detail.active_days || 0)} 天`),
    analyticsDetailRow("订单数", `${Number(detail.orders || 0)} 单`),
    analyticsDetailRow("累计油品实收", analyticsMetricText("fuel_paid_amount", detail.fuel_paid_amount)),
    analyticsDetailRow("累计升数", analyticsMetricText("volume_liters", detail.volume_liters)),
    analyticsDetailRow("平均客单", analyticsMetricText("average_ticket", detail.average_ticket)),
    analyticsDetailRow("平均每单升数", analyticsMetricText("average_volume_per_order", detail.average_volume_per_order)),
  );
  body.appendChild(statsSection);

  const preferenceSection = analyticsNode("details", "analytics-detail-section");
  preferenceSection.appendChild(analyticsNode("summary", "", "偏好与优惠"));
  preferenceSection.append(
    analyticsDetailRow("常购油品", detail.favorite_oil || "—"),
    analyticsDetailRow("常用支付方式", detail.favorite_payment || "—"),
    analyticsDetailRow("常见消费时段", detail.common_time_range || "—"),
  );
  body.appendChild(preferenceSection);

  const discountSection = analyticsNode("section", "analytics-detail-section");
  discountSection.appendChild(analyticsNode("h3", "", "优惠与充值"));
  discountSection.append(
    analyticsDetailRow("优惠金额", analyticsMetricText("discount_amount", detail.discount_amount)),
    analyticsDetailRow("优惠率", analyticsMetricText("discount_rate", detail.discount_rate)),
  );
  const recharge = detail.recharge_signal || {};
  discountSection.appendChild(analyticsDetailRow("充值行为", recharge.has_recharge ? `累计充值 ${analyticsMetricText("recharge_amount", recharge.recharge_amount)}` : "无充值记录"));
  body.appendChild(discountSection);

  const changeSection = analyticsNode("section", "analytics-detail-section");
  changeSection.appendChild(analyticsNode("h3", "", "最近窗口变化"));
  const change = detail.recent_change || {};
  ["fuel_paid_amount", "orders"].forEach((key) => {
    const entry = change[key] || {};
    const meta = ANALYTICS_METRIC_LABELS[key];
    changeSection.appendChild(analyticsDetailRow(
      meta.label,
      `本期 ${analyticsMetricText(key, entry.recent)} · 前期 ${analyticsMetricText(key, entry.previous)}`,
    ));
  });
  body.appendChild(changeSection);

  const qualitySection = analyticsNode("details", "analytics-detail-section");
  qualitySection.appendChild(analyticsNode("summary", "", "数据完整性与疑似关联"));
  const completeness = detail.data_completeness || {};
  qualitySection.append(
    analyticsDetailRow("手机号记录", completeness.has_phone ? "有" : "无"),
    analyticsDetailRow("加油卡记录", completeness.has_card ? "有" : "无"),
    analyticsDetailRow("车牌记录", completeness.has_plate ? "有" : "无"),
    analyticsDetailRow("分析截止业务日", completeness.cutoff || "—"),
    analyticsDetailRow("客户识别覆盖率", completeness.identified_coverage_rate == null ? "—" : `${(Number(completeness.identified_coverage_rate) * 100).toFixed(2)}%`),
  );
  body.appendChild(qualitySection);

  const linksSection = analyticsNode("section", "analytics-detail-section");
  linksSection.appendChild(analyticsNode("h3", "", "疑似身份关联（仅提示，不合并统计）"));
  const links = Array.isArray(detail.possible_identity_links) ? detail.possible_identity_links : [];
  if (!links.length) {
    linksSection.appendChild(analyticsNode("p", "field-hint", "无疑似关联。"));
  } else {
    links.forEach((link) => {
      const signals = (link.signals || []).map((signal) => ({ phone: "手机号相同", card: "加油卡相同", plate: "车牌相同" }[signal] || signal)).join("、");
      linksSection.appendChild(analyticsNode("p", "analytics-detail-reason", `${link.customer_id}：${signals}`));
    });
  }
  body.appendChild(linksSection);
}

function loadAnalyticsCustomerDetail(customerId) {
  if (!customerId) return;
  renderAnalyticsDetailLoading(customerId);
  const detailPane = el("customer-detail-pane");
  if (detailPane) detailPane.scrollTop = 0;
  const scope = analyticsBeginScope("detail");
  const query = analyticsV2.cutoff ? `?cutoff=${encodeURIComponent(analyticsV2.cutoff)}` : "";
  fetchJson(`/api/analytics/customers/${encodeURIComponent(customerId)}${query}`, scope.options)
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
  loadAnalyticsCustomerDetail(customerId);
}

// 站点切换：中止在途请求并清空客户名单和详情。
function resetAnalyticsForStationSwitch() {
  analyticsAbortAll();
  PetrolAnalyticsUI.applyStationSwitch(analyticsV2);
  analyticsCustomersPayload = null;
  const search = el("customer-lookup-input");
  if (search) search.value = "";
  if (el("customer-lookup-results")) el("customer-lookup-results").textContent = "";
  if (el("customer-platform-panel")) el("customer-platform-panel").hidden = true;
  analyticsOverviewPayload = null;
  renderAnalyticsLoading();
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "站点已切换";
  renderAnalyticsCustomerListMessage("站点已切换", "客户名单已清空，正在读取新站点数据。");
}


async function loadReportHistory() {
  try {
    renderReportHistory(await fetchJson("/api/reports/history"));
  } catch {
    renderReportHistory({ reports: [] });
  }
}

function renderReportHistory(payload) {
  const target = el("report-history");
  if (!target) return;
  const batches = reportHistoryRows(payload);
  target.textContent = "";
  if (!batches.length) {
    target.className = "history-list empty-state";
    target.append(
      analyticsNode("strong", "", "暂无报表记录"),
      analyticsNode("span", "", "生成报表后将在这里按日期展示。"),
    );
    return;
  }
  target.className = "history-list";
  batches.forEach((row) => {
    const article = analyticsNode("article", "history-row");
    const meta = document.createElement("div");
    meta.append(
      analyticsNode("strong", "", row.filename || row.upload_id || "订单明细"),
      analyticsNode("span", "", row.time || ""),
      analyticsNode("small", "", row.folder || ""),
    );
    const links = document.createElement("div");
    Object.entries(row.reports || {}).forEach(([reportType, filename]) => {
      const link = analyticsNode("a", "download-pill", filename);
      link.href = `/api/reports/download/${encodeURIComponent(row.upload_id)}/${encodeURIComponent(filename)}`;
      link.dataset.reportType = reportType;
      links.appendChild(link);
    });
    article.append(meta, links);
    target.appendChild(article);
  });
}

async function loadOperationLogs() {
  try {
    const payload = await fetchJson("/api/logs");
    const target = el("operation-log");
    if (!target) return;
    const logs = operationLogRows(payload);
    target.textContent = "";
    if (!logs.length) {
      target.className = "simple-table empty-state";
      target.append(
        analyticsNode("strong", "", "暂无操作记录"),
        analyticsNode("span", "", "文件上传、报表生成等关键动作会记录在这里。"),
      );
      return;
    }
    target.className = "simple-table";
    logs.forEach((row) => target.appendChild(operationLogNode(
      row.action || row.title || "操作",
      row.detail || row.time || "",
    )));
  } catch {
    // local log fallback
  }
}

let importBatches = [];
let sourceBatches = [];

function setImportsMessage(type, text) {
  const target = el("imports-result");
  if (!target) return;
  target.className = `dashboard-status-text imports-status-text ${type || ""}`;
  target.textContent = text;
}

async function loadImportBatches() {
  if (!el("imports-list")) return;
  try {
    const payload = await fetchJson("/api/imports");
    importBatches = payload.batches || [];
    renderImportBatches(importBatches);
  } catch (error) {
    setImportsMessage("error", `导入记录加载失败：${error.message}`);
  }
}

function renderImportBatches(batches) {
  const target = el("imports-list");
  if (!target) return;
  if (!batches.length) {
    target.className = "imports-list empty-state";
    target.innerHTML = `<strong>暂无上传记录</strong><span>上传订单明细后将在这里按文件展示。</span>`;
    return;
  }
  target.className = "imports-list";
  target.innerHTML = batches.map((batch) => {
    const isShiftReport = batch.kind === "shift_report";
    const badge = `<span class="kind-badge ${isShiftReport ? "shift-report" : "order"}">${isShiftReport ? "班报" : "订单"}</span>`;
    const counts = batch.order_counts || {};
    const flags = batch.day_flags || {};
    const chips = (batch.business_dates || []).map((day) => {
      const flagged = flags[day]?.has_shift || flags[day]?.has_reports;
      return `<span class="day-chip${flagged ? " flagged" : ""}" title="${flagged ? "该业务日已有交接班/报表数据" : ""}">${day}</span>`;
    }).join("");
    const countsHtml = isShiftReport
      ? `<div class="import-row-counts"><span>班次日期 ${escapeAttribute(batch.shift_date || "--")}</span><strong>${batch.gun_count || 0} 枪</strong></div>`
      : `<div class="import-row-counts">
        <span>油品 ${counts.fuel || 0}</span>
        <span>充值 ${counts.recharge || 0}</span>
        <span>便利店 ${counts.store || 0}</span>
        <strong>合计 ${counts.total || 0}</strong>
      </div>`;
    return `<article class="import-row">
      <div class="import-row-main">
        ${badge}<strong>${escapeAttribute(batch.filename)}</strong>
        <span>导入时间 ${batch.created_at || "--"}</span>
        <div class="day-chip-list">${chips || '<span class="day-chip">无业务日</span>'}</div>
      </div>
      ${countsHtml}
      <button type="button" class="ghost-button danger" data-delete-import="${escapeAttribute(batch.id)}">删除</button>
    </article>`;
  }).join("");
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

async function deleteImportBatch(batchId) {
  const batch = importBatches.find((item) => item.id === batchId);
  if (!batch) return;
  if (!confirmBatchDeletion(batch)) return;
  try {
    const payload = await fetchJson(`/api/imports/${encodeURIComponent(batchId)}`, { method: "DELETE" });
    const message = deletionSuccessMessage(payload);
    setImportsMessage("success", message);
    showToast("success", message);
    logOperation("删除上传记录", message);
    await loadImportBatches();
    await loadCurrentDashboard();
  } catch (error) {
    setImportsMessage("error", `删除失败：${error.message}`);
    toastError("删除记录失败：", error);
  }
}

async function deleteSourceBatch(batchId) {
  const source = sourceBatches.find((item) => item.id === batchId);
  if (!source) return;
  if (!importBatches.length) await loadImportBatches();
  const known = importBatches.find((item) => item.id === batchId);
  const batch = known || { ...source, business_dates: activeBusinessDate ? [activeBusinessDate] : [], day_flags: {} };
  if (!confirmBatchDeletion(batch)) return;
  try {
    const payload = await fetchJson(`/api/imports/${encodeURIComponent(batchId)}`, { method: "DELETE" });
    const message = deletionSuccessMessage(payload);
    setMessage("success", message);
    showToast("success", message);
    logOperation("删除来源记录", message);
    await loadCurrentDashboard();
    await loadImportBatches();
  } catch (error) {
    setMessage("error", `删除失败：${error.message}`);
    toastError("删除来源记录失败：", error);
  }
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
  const root = el("shift-report-panel");
  if (!root) return;
  const payload = latestBusinessDayPayload;
  const report = payload?.shift_report;
  if (!payload || !report) {
    root.innerHTML = `<section class="module-card empty-state shift-report-empty"><strong>待上传综合班报表</strong><span>请使用“上传综合班报”选择班报文件；导入后这里展示逐枪泵码、双口径汇总与自动对账。</span><button id="shift-upload-trigger" class="secondary-button" type="button">上传综合班报</button></section>`;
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
  const warnings = (report.warnings || []).map((text) => `<li>${escapeAttribute(text)}</li>`).join("");
  const caliberCard = (label, value, note = "") => `<div class="caliber-metric"><span>${label}</span><strong>${value}</strong>${note ? `<small>${note}</small>` : ""}</div>`;
  root.innerHTML = `
    <div id="shift-feedback" class="shift-feedback" role="status" aria-live="polite"></div>
    <section class="module-card shift-hero">
      <div class="shift-hero-main">
        <span class="shift-hero-label">班次</span>
        <strong class="shift-hero-title">${escapeAttribute(report.shift_label || report.shift_date || "--")}</strong>
        <span class="shift-hero-time">${escapeAttribute(report.shift_start || "--")} ~ ${escapeAttribute(report.shift_end || "--")}</span>
      </div>
      <div class="shift-hero-meta">
        <div><span>来源文件</span><strong>${escapeAttribute(report.filename || "--")}</strong></div>
        <div><span>抬头站名</span><strong>${escapeAttribute(report.report_station_name || "--")}</strong></div>
      </div>
      <div class="shift-hero-status shift-confirm-cell">
        ${confirmed
          ? `<span class="confirm-badge confirmed large">已确认</span>${confirmedBy ? `<span class="shift-confirmer">确认人：${escapeAttribute(confirmedBy)}</span>` : ""}`
          : '<span class="confirm-badge pending large">未确认</span><input id="shift-confirm-by" type="text" placeholder="确认人（可留空）" /><button id="confirm-shift-report" class="primary-button" type="button">确认班报</button>'}
      </div>
    </section>
    ${warnings ? `<section class="module-card shift-warnings"><div class="panel-heading"><h2>班报告警</h2></div><ul>${warnings}</ul></section>` : ""}
    <section class="module-card">
      <div class="panel-heading"><h2>逐枪泵码表</h2><span>来自油机综合班报表；漏传油量大于 0 的枪号已标红</span></div>
      <div class="shift-table-scroll">${renderShiftGunTable(report)}</div>
    </section>
    <section class="module-card">
      <div class="panel-heading"><h2>销量双口径汇总</h2><span>${caliberNote}</span></div>
      <div class="caliber-cards">
        ${caliberCard("油机毛走字合计", `${money.format(gross)} 升`)}
        ${caliberCard("回罐修订", hasReturned ? `${money.format(returnedTotal)} 升` : "系统口径 0.00 升")}
        ${caliberCard("净销量", `${money.format(net)} 升`)}
        ${caliberCard("订单口径油量", `${money.format(orderVolume)} 升`)}
        ${caliberCard("差异（毛−订单）", `${money.format(round2(gross - orderVolume))} 升`)}
        ${caliberCard("差异（净−订单）", `${money.format(round2(net - orderVolume))} 升`)}
      </div>
    </section>
    <section class="module-card">
      <div class="panel-heading"><h2>自动对账</h2><span>订单口径与油机班报口径自动比对</span></div>
      <div id="shift-reconciliation-list" class="reconciliation-list"></div>
    </section>
    <section class="module-card">
      <div class="panel-heading"><h2>分油品统计</h2><span>来自班报「油品销售统计表」区块</span></div>
      <div class="shift-table-scroll">${renderShiftOilTable(report)}</div>
    </section>
  `;
  renderReconciliation(payload.reconciliation || [], "shift-reconciliation-list");
}

async function confirmShiftReport() {
  if (!activeBusinessDate) return;
  const confirmedBy = el("shift-confirm-by")?.value.trim() || "";
  const result = await fetchJson(`/api/business-days/${encodeURIComponent(activeBusinessDate)}/confirm-shift-report`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmed_by: confirmedBy }),
  });
  shiftConfirmedBy[activeBusinessDate] = result?.confirmed_by || confirmedBy;
  setMessage("success", `${activeBusinessDate} 班报已确认。`);
  showToast("success", `${activeBusinessDate} 班报已确认。`);
  logOperation("确认班报", confirmedBy ? `${activeBusinessDate}（确认人：${confirmedBy}）` : activeBusinessDate);
  forcedWorkflowStep = null;
  await loadDashboardDay(activeBusinessDate);
}

async function saveReturnOilSupplement() {
  const feedback = el("return-oil-save-feedback");
  const showFeedback = (message, type) => {
    if (!feedback) return;
    feedback.className = `tank-save-feedback ${type}`;
    feedback.textContent = message;
  };
  if (!activeBusinessDate) {
    showFeedback("请先选择业务日后再保存。", "error");
    return;
  }
  const rows = [["92#", el("return-oil-92")?.value], ["95#", el("return-oil-95")?.value], ["0#", el("return-oil-0")?.value]]
    .filter(([, value]) => value !== "" && value != null)
    .map(([oil, value]) => ({ oil, liters: Number(value) }));
  if (rows.some((row) => !Number.isFinite(row.liters))) {
    showFeedback("回罐升数存在非法数值，请检查后再保存。", "error");
    return;
  }
  await fetchJson(`/api/business-days/${encodeURIComponent(activeBusinessDate)}/supplements/return_oil`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      data: {
        rows,
        cash_actual: nullableNumber(el("shift-cash-actual")?.value),
        handover_person: el("shift-handover-person")?.value.trim() || "",
        note: el("shift-handover-note")?.value.trim() || "",
      },
      recorded_by: el("return-oil-recorded-by")?.value.trim() || "",
      reason: "回罐与交接补录",
    }),
  });
  showFeedback("已保存", "success");
  showToast("success", "回罐与交接补录已保存。");
  logOperation("保存回罐补录", `${activeBusinessDate} 分油品回罐 ${rows.length} 条`);
  await loadDashboardDay(activeBusinessDate);
}

async function persistShiftDraft() {
  if (!activeBusinessDate) return false;
  const tankRows = tankRecords.filter((row) => [
    "opening_total_height", "opening_water_height", "opening_liters", "incoming_liters",
    "transfer_liters", "closing_total_height", "closing_liters",
  ].some((field) => row[field] !== "" && row[field] !== null && row[field] !== undefined));
  if (!tankRows.length) return true;
  try {
    await fetchJson(`/api/shifts/${encodeURIComponent(activeBusinessDate)}/draft`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload: { tank_rows: tankRows } }),
    });
    return true;
  } catch (error) {
    setShiftFeedback(`草稿保存失败：${error.message}`, "warning");
    return false;
  }
}

function validateTankEntryRows() {
  const fields = [
    "opening_total_height", "opening_water_height", "opening_liters", "incoming_liters",
    "transfer_liters", "closing_total_height", "closing_liters",
  ];
  for (const row of tankRecords) {
    if (fields.some((field) => row[field] !== "" && row[field] !== null && row[field] !== undefined && !Number.isFinite(Number(row[field])))) {
      return `${row.tank_no}号罐（${row.oil}）存在非法数值，请检查后再保存。`;
    }
  }
  return "";
}

async function saveTankEntry() {
  const feedback = el("tank-save-feedback");
  const showFeedback = (message, type) => {
    if (!feedback) return;
    feedback.className = `tank-save-feedback ${type}`;
    feedback.textContent = message;
  };
  if (!activeBusinessDate) {
    showFeedback("请先选择业务日后再保存。", "error");
    return;
  }
  const error = validateTankEntryRows();
  if (error) {
    showFeedback(error, "error");
    return;
  }
  const saved = await persistShiftDraft();
  showFeedback(saved ? "已保存" : "保存失败，请稍后重试。", saved ? "success" : "error");
}

function scheduleShiftDraftSave() {
  clearTimeout(shiftDraftTimer);
  shiftDraftTimer = setTimeout(() => persistShiftDraft(), 500);
}

function renderTankEntryRows(targetId = "tank-entry-rows") {
  const target = el(targetId);
  if (!target) return;
  const fields = ["opening_total_height", "opening_water_height", "opening_liters", "incoming_liters", "transfer_liters", "closing_total_height", "closing_liters"];
  const optionalMeasurements = new Set(["opening_total_height", "opening_water_height", "closing_total_height"]);
  target.innerHTML = `<div class="selected-gun-table-head"><span>罐号</span><span>品种</span><span>接班油水总高</span><span>接班水高</span><span>接班净油升数</span><span>原发进油升数</span><span>库存调整/移库</span><span>交班油水总高</span><span>交班净油升数</span></div>${tankRecords.map((row) => `<div class="selected-gun-row tank-row"><strong>${escapeAttribute(row.tank_no)}号罐<small>${escapeAttribute(row.oil)}</small></strong>${fields.map((field) => { const optional = optionalMeasurements.has(field); return `<input data-tank-no="${escapeAttribute(row.tank_no)}" data-tank-oil="${escapeAttribute(row.oil)}" data-tank-field="${field}" value="${escapeAttribute(row[field] ?? "")}" inputmode="decimal" placeholder="${optional ? "现场实测（可选）" : "自动取得，可修订"}" title="${optional ? "综合班报不提供此高度；仅完整现场交接时选填" : "来自综合班报；仅在数据有误时修订"}" />`; }).join("")}</div>`).join("")}`;
}

function bindEvents() {
  document.querySelectorAll("[data-target-view]").forEach((button) => {
    button.addEventListener("click", (event) => {
      const target = event.currentTarget?.dataset?.targetView;
      if (target === "analytics" && event.currentTarget.closest('[data-view="today"]')) analyticsDashboardTab = "today";
      if (target) {
        closeGlobalNav();
        showView(target);
      }
    });
  });
  el("global-nav-toggle")?.addEventListener("click", openGlobalNav);
  el("global-nav-close")?.addEventListener("click", closeGlobalNav);
  el("global-nav-backdrop")?.addEventListener("click", closeGlobalNav);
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
    if (event.target.closest("#workflow-show-full-shift")) {
      var shiftDetail = el("workflow-shift-detail");
      if (shiftDetail) shiftDetail.hidden = false;
      window.dispatchEvent(new CustomEvent("petrol:today-handover-activate", { detail: { businessDate: activeBusinessDate } }));
    }
    if (event.target.closest("#workflow-hide-full-shift")) {
      var shiftDetailPanel = el("workflow-shift-detail");
      if (shiftDetailPanel) shiftDetailPanel.hidden = true;
    }
    if (event.target.closest("#workflow-confirm-result")) {
      confirmShiftReport().catch(function handle(error) {
        toastError("确认失败：", error);
      });
    }
    if (event.target.closest("#workflow-acknowledge-difference") || event.target.closest("#workflow-review-complete")) {
      forcedWorkflowStep = 4;
      renderTodayWorkspace(latestBusinessDayPayload);
    }
    if (event.target.closest("#workflow-open-report-preview")) showView("report-preview");
    const completedReportDownload = event.target.closest("[data-report-download]");
    if (completedReportDownload) triggerDownload(completedReportDownload.dataset.reportDownload, completedReportDownload.dataset.reportFilename);
    if (event.target.closest("#completed-regenerate")) {
      showView("report-preview");
    }
    if (event.target.closest("#return-to-workflow")) {
      forcedWorkflowStep = 1;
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
      renderHistorySection(historySection.dataset.historySection, historicalBusinessDayPayload);
    }
    if (event.target.closest("#history-back")) {
      historyDetailRequestToken += 1;
      historicalBusinessDayPayload = null;
      el("history-day-detail").hidden = true;
      el("business-day-history-list").hidden = false;
      el("history-correction-tools").hidden = true;
    }
    const historyDeleteSource = event.target.closest("[data-history-delete-source]");
    if (historyDeleteSource) {
      deleteHistoricalSourceBatch(historyDeleteSource.dataset.historyDeleteSource).catch(function handle(error) {
        toastError("删除失败：", error);
      });
    }
    if (event.target.closest("#top-order-upload-trigger")) openSmartImportPicker(el("top-order-upload-trigger"), "order");
    if (event.target.closest("#top-shift-upload-trigger")) openSmartImportPicker(el("top-shift-upload-trigger"), "shift_report");
    if (event.target.closest("#hero-order-upload-trigger")) openSmartImportPicker(el("hero-order-upload-trigger"), "order");
    if (event.target.closest("#hero-shift-upload-trigger")) openSmartImportPicker(el("hero-shift-upload-trigger"), "shift_report");
    if (event.target.closest("#first-use-order-upload-trigger")) openSmartImportPicker(el("first-use-order-upload-trigger"), "order");
    if (event.target.closest("#first-use-shift-upload-trigger")) openSmartImportPicker(el("first-use-shift-upload-trigger"), "shift_report");
    if (event.target.closest("#shift-upload-trigger")) openSmartImportPicker(el("shift-upload-trigger"), "shift_report");
    if (event.target.closest("#workflow-upload-shift-report")) openSmartImportPicker(el("workflow-upload-shift-report"), "shift_report");
    const trendChip = event.target.closest("[data-trend-series]");
    if (trendChip) {
      activeTrendSeries = trendChip.dataset.trendSeries;
      renderTrendChart(latestBusinessDayPayload?.analytics, latestSummary);
    }
    const deleteImport = event.target.closest("[data-delete-import]");
    if (deleteImport) deleteImportBatch(deleteImport.dataset.deleteImport);
    const deleteSource = event.target.closest("[data-delete-source]");
    if (deleteSource) deleteSourceBatch(deleteSource.dataset.deleteSource);
    if (event.target.closest("#add-station")) addStation().catch((error) => setStationManageStatus(`新增站点失败：${error.message}`));
    const deleteStationButton = event.target.closest("[data-delete-station]");
    if (deleteStationButton) deleteStation(deleteStationButton.dataset.deleteStation);
    if (event.target.closest("#save-non-oil-supplement")) saveNonOilSupplement().catch((error) => {
      setMessage("error", error.message);
      toastError("补录保存失败：", error);
    });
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
    if (event.target.closest("#add-price-detail-row")) {
      priceDetailRows.push(emptyPriceDetailRow());
      renderPriceDetailRows();
    }
    if (event.target.closest("#save-price-detail-supplement")) savePriceDetailSupplement().catch((error) => {
      setMessage("error", error.message);
      toastError("快报明细保存失败：", error);
    });
    const removePriceDetail = event.target.closest("[data-remove-price-detail-index]");
    if (removePriceDetail) {
      priceDetailRows.splice(Number(removePriceDetail.dataset.removePriceDetailIndex), 1);
      renderPriceDetailRows();
    }
    const segment = event.target.closest("[data-segment-index]");
    if (segment) {
      // 扇区/排行行点击：高亮该项并联动抽屉；再次点击同一项取消选中恢复全量
      const segmentType = segment.dataset.chartType;
      const segmentIndex = Number(segment.dataset.segmentIndex);
      const alreadyActive = activeSegment.type === segmentType && activeSegment.index === segmentIndex;
      showChartDetail(segmentType, alreadyActive ? null : segmentIndex, segment);
    } else {
      const chart = event.target.closest("[data-chart-detail]");
      if (chart) showChartDetail(chart.dataset.chartDetail, null, chart);
    }
    if (event.target.closest("#chart-detail-backdrop") || event.target.closest("#chart-detail-close")) closeChartDetail();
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
      renderCustomerActionTabs(analyticsOverviewPayload?.customer_intelligence?.action_summary || {});
      loadAnalyticsCustomers();
    }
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
      withButtonLoading(el("confirm-shift-report"), confirmShiftReport).catch((error) => {
        setShiftFeedback(`班报确认失败：${error.message}`, "error");
        toastError("班报确认失败：", error);
      });
    }
    if (event.target.closest("#save-return-oil-supplement")) saveReturnOilSupplement().catch((error) => {
      setShiftFeedback(`补录保存失败：${error.message}`, "error");
      toastError("补录保存失败：", error);
    });
    if (event.target.closest("#save-tank-entry")) saveTankEntry();
  });
  document.addEventListener("input", (event) => {
    if (event.target.matches("[data-tank-field]")) {
      const row = tankRecords.find((item) => item.tank_no === Number(event.target.dataset.tankNo) && item.oil === event.target.dataset.tankOil);
      if (row) row[event.target.dataset.tankField] = event.target.value;
      scheduleShiftDraftSave();
    }
    if (event.target.matches("[data-price-detail-field]")) {
      const row = priceDetailRows[Number(event.target.dataset.priceDetailIndex)];
      if (row) row[event.target.dataset.priceDetailField] = event.target.value;
    }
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
      if (event.key === "Escape" && !smartImportCommitting) {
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
    if (chartDetailIsOpen()) {
      trapChartDetailFocus(event);
      if (event.key === "Escape") {
        event.preventDefault();
        closeChartDetail();
      }
      return;
    }
    if (el("customer-platform-panel") && !el("customer-platform-panel").hidden && event.key === "Escape") {
      event.preventDefault(); closeCustomerPlatformAccounts(); return;
    }
    if (event.key === "Enter" || event.key === " ") {
      const chart = event.target.closest("[data-chart-detail]");
      if (chart && event.target === chart) {
        event.preventDefault();
        showChartDetail(chart.dataset.chartDetail, null, chart);
      }
    }
  });
  window.addEventListener("pagehide", () => {
    if (smartImportPreview && !smartImportCommitted && !smartImportCommitting) cancelSmartImportPreview();
  });
  el("business-day-select")?.addEventListener("change", (event) => {
    selectPreviewBusinessDate(event.target.value);
  });
  el("station-select")?.addEventListener("change", (event) => switchActiveStation(event.target.value));
  el("supplement-business-date")?.addEventListener("change", (event) => loadManualSupplements(event.target.value));
  document.addEventListener("change", (event) => {
    if (event.target.matches("#business-day-boundary, #density-92, #density-95, #density-0, #tank-difference-threshold, #settings-payment-mapping, [data-settings-map]")) markStationSettingsDirty();
  });
}

bindEvents();
renderShiftReportPanel();
updateClock();
setInterval(updateClock, 1000);
checkHealth();
loadCurrentDashboard();
loadReportHistory();
loadOperationLogs();
refreshHubBadges();
loadStationSettings();
