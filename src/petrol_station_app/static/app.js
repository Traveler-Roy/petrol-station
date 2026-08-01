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
  { tank_no: 1, oil: "柴油" },
  { tank_no: 1, oil: "92#" },
  { tank_no: 2, oil: "92#" },
  { tank_no: 3, oil: "92#" },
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

function showView(view, updateUrl) {
  var targetView = validViews.has(view) ? view : "today";
  document.querySelectorAll(".view-panel").forEach(function toggle(panel) {
    panel.classList.toggle("active", panel.dataset.view === targetView);
  });
  document.querySelectorAll("[data-target-view]").forEach(function toggle(button) {
    button.classList.toggle("active", button.dataset.targetView === targetView);
  });
  if (updateUrl !== false) history.replaceState(null, "", "#" + targetView);
  if (targetView === "history" && typeof loadBusinessDayHistory === "function") loadBusinessDayHistory();
  if (targetView === "settings") loadStationSettings();
  if (targetView === "imports") loadImportBatches();
  // 经营分析按需加载：只有进入该视图才请求 /api/analytics/*。
  if (targetView === "analytics") loadAnalyticsView();
}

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

async function refreshHubBadges() {
  if (!document.querySelector("[data-hub-count]")) return;
  try {
    const history = await fetchJson("/api/reports/history");
    updateHubBadge("report-management", (history.batches || []).length);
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

function logOperation(title, detail) {
  const target = el("operation-log");
  if (!target) return;
  if (target.classList.contains("empty-state")) {
    target.className = "simple-table";
    target.innerHTML = "";
  }
  const row = document.createElement("div");
  row.innerHTML = `<strong>${title}</strong><span>${detail}</span>`;
  target.prepend(row);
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

function smartImportSelectionHasMismatch() {
  const kinds = selectedSmartImportRows().map((row) => row.dataset.smartImportKind);
  if (!kinds.includes("order") || !kinds.includes("shift_report")) return false;
  const dates = [];
  selectedSmartImportRows().forEach((row) => {
    (row.dataset.smartImportDates || "").split(",").forEach((date) => {
      if (date) dates.push(date);
    });
  });
  return new Set(dates).size > 1;
}

function updateSmartImportConfirmState() {
  const confirm = el("smart-import-confirm");
  const mismatch = el("smart-import-mismatch-row");
  const acknowledgement = el("smart-import-mismatch");
  const validation = el("smart-import-validation");
  if (!confirm || !mismatch || !acknowledgement) return;
  const hasSelection = selectedSmartImportRows().length > 0;
  const requiresAcknowledgement = smartImportSelectionHasMismatch();
  mismatch.hidden = !requiresAcknowledgement;
  if (!requiresAcknowledgement) acknowledgement.checked = false;
  if (validation) validation.hidden = true;
  confirm.disabled = !hasSelection || (requiresAcknowledgement && !acknowledgement.checked);
}

function duplicateSmartImportRecoveryDates(payload, mode) {
  const files = Array.isArray(payload && payload.files) ? payload.files : [];
  if (mode !== "shift_report" || !files.length) return [];
  if (!files.every((item) => item && item.kind === "duplicate" && item.report_type === "shift_report")) return [];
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
  status.textContent = `已识别 ${payload.files.length} 个文件，请确认后导入。业务日从表内时间识别，不使用文件名；当前业务日边界为 ${payload.boundary || "08:00"}。`;
  (payload.files || []).forEach((item) => {
    const row = document.createElement("article");
    row.className = `smart-import-file-row ${item.status || ""}`;
    row.dataset.smartImportFileId = item.id;
    row.dataset.smartImportKind = item.kind || "unknown";
    row.dataset.smartImportDates = (item.business_dates || []).join(",");
    const pick = document.createElement("input");
    pick.className = "smart-import-selection";
    pick.type = "checkbox";
    const isCurrentMode = item.kind === smartImportMode;
    const wrongEntry = !isCurrentMode && (item.kind === "order" || item.kind === "shift_report");
    const hiddenReference = item.kind === "reference";
    pick.checked = Boolean(isCurrentMode && item.status === "ready");
    pick.disabled = item.status === "skipped" || !isCurrentMode;
    pick.setAttribute("aria-label", `选择 ${item.filename || "文件"}`);
    row.appendChild(pick);
    const content = document.createElement("div");
    content.className = "smart-import-file-content";
    appendSmartImportText(content, "strong", item.filename || "未命名文件");
    const kindNames = { order: "订单明细", shift_report: "综合班报", duplicate: "重复文件", unknown: "无法识别" };
    appendSmartImportText(content, "span", `${kindNames[item.kind] || "不支持的文件"} · ${(item.business_dates || []).join("、") || "未识别业务日"}`, "smart-import-file-meta");
    (item.messages || []).forEach((message) => appendSmartImportText(content, "small", message, "smart-import-file-message"));
    if (wrongEntry) {
      const wrongEntryMessage = item.kind === "order"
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
  setMessage("loading", "正在识别所选 Excel 文件...");
  const payload = await fetchJson("/api/smart-import/preview", { method: "POST", body: form });
  smartImportPreview = payload;
  smartImportCommitted = false;
  const duplicateDates = duplicateSmartImportRecoveryDates(payload, smartImportMode);
  if (duplicateDates.length) {
    const date = duplicateDates[duplicateDates.length - 1];
    const message = `综合班报已上传，已进入业务日 ${date}。`;
    setMessage("info", message);
    showToast("info", message);
    await cancelSmartImportPreview();
    forcedWorkflowStep = null;
    const refreshed = await refreshSmartImportAfterCommit(duplicateDates);
    if (!refreshed) setMessage("warning", "班报已上传，但页面刷新失败，请手动刷新。");
    return;
  }
  renderSmartImportPreview(payload);
  setSmartImportDialogOpen(true);
}

function smartImportSelections() {
  return Array.from(document.querySelectorAll("[data-smart-import-file-id]")).map((row) => {
    const fileId = row.dataset.smartImportFileId;
    const checkbox = row.querySelector(".smart-import-selection");
    return { file_id: fileId, selected: Boolean(checkbox && checkbox.checked) };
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
    await loadImportBatches();
    await refreshHubBadges();
    return true;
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
    if (analyticsViewIsActive()) loadAnalyticsView();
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
    renderSummary(null);
    renderHero(null);
    renderTrendChart(null, null);
    renderReconciliation([]);
    renderSourceBatches([]);
    renderShiftReportPanel();
    renderFirstUseImportCard(false);
    setMessage("muted", "暂无历史订单，请上传订单明细。");
    renderTodayWorkspace(null);
    return;
  }
  uploadId = payload.upload_id || null;
  activeBusinessDate = payload.business_date;
  latestBusinessDayPayload = payload;
  if (el("supplement-business-date")) el("supplement-business-date").value = payload.business_date;
  latestSummary = payload.summary;
  if (el("dashboard-current-label")) el("dashboard-current-label").textContent = `${payload.business_date || ""} · ${payload.filename || ""}`;
  renderSummary(payload.summary);
  renderHero(payload);
  renderTrendChart(payload.analytics, payload.summary);
  renderReconciliation(payload.reconciliation || []);
  renderSourceBatches(payload.source_batches || []);
  renderShiftReportPanel();
  renderFirstUseImportCard(true);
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
  var detailButton = workflowButton("workflow-show-full-shift", "查看完整班报", "secondary-button");
  result.className = issue ? "workflow-review warning" : "workflow-review success";
  title.textContent = issue ? "发现 1 项需要确认" : "核对通过";
  values.textContent = shiftCheck && shiftCheck.system_value != null
    ? "订单口径 " + formatNumber(shiftCheck.system_value) + " 升；班报口径 "
      + formatNumber(shiftCheck.reference_value) + " 升；差异 "
      + formatNumber(shiftCheck.difference) + " 升。"
    : "系统已完成订单与班报核对。";
  result.append(title, values, detailButton);
  target.replaceChildren(
    headingBlock("核对订单与班报差异", "先看核对结论，需要时再展开逐枪泵码。"),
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
      "确认后，该业务日将标记为已确认，随后即可生成正式报表。",
    ),
    recap,
    workflowButton("workflow-confirm-result", "确认班报核对结果"),
  );
}

function renderWorkflowStepFive(target, payload) {
  var orderOnly = payload && payload.shift_report_mode === "skipped";
  target.replaceChildren(
    headingBlock(
      orderOnly ? "生成仅订单数据报表" : "生成今天的经营报表",
      orderOnly
        ? "本次报表仅基于订单数据；以后补传班报后，需要重新核对并生成报表。"
        : "系统将生成销售日报、支付汇总和班报核对表。",
    ),
    workflowButton("workflow-generate-reports", "生成经营报表"),
  );
  if (payload && payload.latest_report && payload.latest_report.generated) {
    target.append(workflowButton("workflow-download-existing", "下载已生成报表", "secondary-button"));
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
    var status = step.querySelector("small");
    step.classList.toggle("complete", stepNumber < state.currentStep || state.complete);
    step.classList.toggle("current", stepNumber === state.currentStep && !state.complete);
    if (status) {
      status.textContent = stepNumber < state.currentStep || state.complete
        ? "已完成"
        : (stepNumber === state.currentStep ? "当前步骤" : "等待");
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
    var download = document.createElement("button");
    name.textContent = names[type] || type;
    filename.textContent = report.files[type].filename;
    download.type = "button";
    download.className = "text-button";
    download.dataset.reportDownload = report.files[type].download_url;
    download.textContent = "下载";
    row.append(name, filename, download);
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
  if (completionMark) completionMark.textContent = orderOnly ? "订单版报表已生成" : "今日工作已完成";
  if (confirmationStatus) confirmationStatus.textContent = orderOnly ? "班报未上传 · 可随时补传" : "班报核对已确认";
  if (uploadShift) uploadShift.hidden = !orderOnly;
  renderCompletedReportBand(payload.latest_report || { files: {} });
  renderCompletedKpis(payload.summary || {});
  renderCompletedDonut("completed-oil-chart", payload.summary.oil_breakdown || [], "volume");
  renderCompletedDonut("completed-payment-chart", payload.summary.payment_breakdown || [], "amount");
  renderTrendChartInto(el("completed-trend-chart"), payload.analytics, payload.summary);
}

function renderLiveOrderDashboard(payload, visible) {
  var panel = el("live-order-dashboard");
  if (!panel) return;
  panel.hidden = !visible;
  if (!visible) return;
  var summary = payload && payload.summary ? payload.summary : {};
  renderCompletedKpis(summary, "live-order-kpi-strip");
  renderCompletedDonut("live-order-oil-chart", summary.oil_breakdown || [], "volume");
  renderCompletedDonut("live-order-payment-chart", summary.payment_breakdown || [], "amount");
  renderTrendChartInto(el("live-order-trend-chart"), payload.analytics, summary);
}

function triggerDownload(url) {
  var link = document.createElement("a");
  link.href = url;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

function downloadCompletedReportBatch() {
  var report = latestBusinessDayPayload && latestBusinessDayPayload.latest_report;
  var files = report && report.files ? Object.keys(report.files) : [];
  files.forEach(function download(type, index) {
    window.setTimeout(function trigger() {
      triggerDownload(report.files[type].download_url);
    }, index * 180);
  });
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
  el("workflow-context").hidden = state.mode === "dashboard" || state.currentStep === 1;
  el("completed-dashboard").hidden = state.mode !== "dashboard";
  renderLiveOrderDashboard(payload, PetrolWorkflow.shouldShowLiveDashboard(payload) && state.mode !== "dashboard");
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
    metrics.textContent =
      "销售额 ¥" + money.format(Number(summary.paid_amount || 0)) +
      " · 销量 " + money.format(Number(summary.total_volume_liters || 0)) + " L" +
      " · 订单记录 " + String(payload.order_count || 0) + " 条" +
      " · 数据来源 " + String(payload.source_count || 0) + " 个";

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
      note.textContent = "当前按 " + boundary + " 切分业务日；次日 " + boundary + " 前的订单归前一业务日。可在系统设置修改。";
    }
    renderBusinessDayHistory(Array.isArray(result.days) ? result.days : []);
  } catch (error) {
    renderEmptyState(list, "历史业务日加载失败", friendlyErrorMessage(error));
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
      renderEmptyState(target, "该业务日还没有报表", "确认结果后，可回到今日工作生成正式报表。");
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

async function openHistoricalBusinessDay(date) {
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
      "/api/business-days/" + encodeURIComponent(date) + "?include_analytics=false",
    );
    if (requestToken !== historyDetailRequestToken) return;
    historicalBusinessDayPayload = payload;
    renderHistorySection("results", payload);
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
  await openHistoricalBusinessDay(businessDate);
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

function showChartDetail(type = "oil", index = null) {
  activeChartDetail = type;
  activeSegment = { type, index };
  chartDetailTrigger = document.activeElement;
  document.body.classList.add("chart-detail-open");
  setChartDetailBackgroundInert(true);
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
  const sidebar = document.querySelector(".sidebar");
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
      section.setAttribute("data-chart-detail-aria-hidden", section.hasAttribute("aria-hidden") ? section.getAttribute("aria-hidden") : "__none__");
      section.setAttribute("aria-hidden", "true");
      Array.from(section.querySelectorAll("button, input, select, textarea, [href], [tabindex]")).forEach((node) => {
        node.setAttribute("data-chart-detail-tabindex", node.hasAttribute("tabindex") ? node.getAttribute("tabindex") : "__none__");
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

// ===== 经营分析 V2：按需加载、过期响应丢弃、脱敏名单、受控手机号查看 =====
const analyticsV2 = PetrolAnalyticsUI.createState();
const analyticsControllers = { overview: null, customers: null, detail: null };
let analyticsCustomerTrigger = null;
let analyticsPinTrigger = null;
let analyticsPinMode = "verify";
let analyticsPinBusy = false;
let analyticsPinExpiryTimer = null;
let analyticsSearchTimer = null;
let analyticsControlsReady = false;

const ANALYTICS_METRIC_LABELS = {
  fuel_paid_amount: { label: "油品实收", unit: "元" },
  fuel_order_count: { label: "油品订单数", unit: "单" },
  volume_liters: { label: "加油量", unit: "升" },
  average_ticket: { label: "平均客单", unit: "元" },
  average_volume_per_order: { label: "平均每单升数", unit: "升" },
  fuel_gross_amount: { label: "挂牌金额", unit: "元" },
  discount_amount: { label: "优惠金额", unit: "元" },
  discount_rate: { label: "优惠率", unit: "" },
  recharge_amount: { label: "充值金额", unit: "元" },
  repeat_customer_count: { label: "复购客户数", unit: "人" },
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

function analyticsViewIsActive() {
  const panel = document.querySelector('[data-view="analytics"]');
  return Boolean(panel && panel.classList.contains("active"));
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
  analyticsSetState(el("analytics-quality-bar"), "analytics-quality-bar", "empty-state", "正在加载", "读取本站已确认业务日与数据质量。");
  analyticsSetState(el("analytics-summary-grid"), "analytics-summary-grid", "empty-state", "正在加载", "近期经营摘要计算中。");
  analyticsSetState(el("analytics-comparison"), "analytics-comparison-grid", "empty-state", "正在加载", "对比最近 7 个与此前 7 个已确认业务日。");
  analyticsSetState(el("analytics-insights"), "analytics-insights", "empty-state", "正在加载", "透明结论生成中。");
  analyticsSetState(el("analytics-temporary"), "analytics-temporary", "empty-state", "正在加载", "读取未确认业务日数据。");
  renderAnalyticsSegmentCards(null);
}

function renderAnalyticsOverviewError(error) {
  if (el("analytics-quality-status")) el("analytics-quality-status").textContent = "加载失败";
  const bar = el("analytics-quality-bar");
  if (bar) {
    analyticsSetState(bar, "analytics-quality-bar", "empty-state", "经营分析加载失败", friendlyErrorMessage(error));
    bar.appendChild(analyticsRetryButton("overview"));
  }
}

function renderAnalyticsQuality(payload) {
  const quality = payload.data_quality || {};
  const temporary = payload.temporary_observations || {};
  const bar = el("analytics-quality-bar");
  if (!bar) return;
  if (!quality.confirmed_day_count) {
    analyticsSetState(bar, "analytics-quality-bar", "empty-state", "暂无已确认业务日", "完成订单导入与班报确认后，这里才会生成正式分析；未确认数据见下方临时观察。");
    return;
  }
  if (el("analytics-quality-status")) {
    el("analytics-quality-status").textContent = quality.sample_sufficient ? "样本充足" : "样本不足，仅供观察";
  }
  bar.className = "analytics-quality-bar";
  bar.textContent = "";
  const items = [
    ["截止业务日", quality.cutoff || "—"],
    ["已确认业务日", `${quality.confirmed_day_count} 天`],
    ["未确认业务日", `${Number(temporary.unconfirmed_day_count || 0)} 天`],
    ["自然日跨度", `${Number(quality.natural_span_days || 0)} 天`],
    ["缺失业务日", `${Number(quality.missing_count || 0)} 天`],
    ["客户识别覆盖率", quality.identified_coverage_rate == null ? "—" : `${(Number(quality.identified_coverage_rate) * 100).toFixed(2)}%`],
  ];
  items.forEach(([label, value]) => {
    const chip = analyticsNode("div", "analytics-quality-item");
    chip.append(analyticsNode("span", "analytics-quality-label", label), analyticsNode("strong", "", value));
    bar.appendChild(chip);
  });
  const missing = Array.isArray(quality.missing_dates) ? quality.missing_dates : [];
  if (missing.length) {
    const note = analyticsNode("p", "analytics-quality-missing", `缺失日期：${missing.join("、")}`);
    bar.appendChild(note);
  }
  if (!quality.sample_sufficient) {
    const warning = analyticsNode("p", "analytics-sample-warning", "样本不足，仅供观察：正式对比至少需要 14 个已确认业务日。");
    bar.appendChild(warning);
  }
}

function renderAnalyticsSummary(payload) {
  const grid = el("analytics-summary-grid");
  if (!grid) return;
  const quality = payload.data_quality || {};
  if (!quality.confirmed_day_count) {
    analyticsSetState(grid, "analytics-summary-grid", "empty-state", "暂无摘要", "没有已确认业务日数据。");
    return;
  }
  const recentDates = quality.recent_dates || [];
  if (el("analytics-summary-note")) {
    el("analytics-summary-note").textContent = `最近 ${recentDates.length} 个已确认业务日${quality.sample_sufficient ? "" : " · 样本不足，仅供观察"}`;
  }
  const summary = payload.recent_summary || {};
  const keys = ["fuel_paid_amount", "fuel_order_count", "volume_liters", "average_ticket", "average_volume_per_order", "discount_rate", "recharge_amount", "repeat_customer_count"];
  grid.className = "analytics-summary-grid";
  grid.textContent = "";
  keys.forEach((key) => {
    const meta = ANALYTICS_METRIC_LABELS[key];
    const card = analyticsNode("div", "analytics-summary-item");
    card.append(analyticsNode("span", "analytics-summary-label", meta.label), analyticsNode("strong", "", analyticsMetricText(key, summary[key])));
    grid.appendChild(card);
  });
}

function renderAnalyticsComparison(payload) {
  const target = el("analytics-comparison");
  if (!target) return;
  const quality = payload.data_quality || {};
  const comparison = payload.comparison || {};
  if (el("analytics-comparison-note")) {
    el("analytics-comparison-note").textContent = `最近 ${(quality.recent_dates || []).length} 个 vs 此前 ${(quality.previous_dates || []).length} 个已确认业务日`;
  }
  const keys = Object.keys(ANALYTICS_METRIC_LABELS).filter((key) => comparison[key]);
  if (!keys.length) {
    analyticsSetState(target, "analytics-comparison-grid", "empty-state", "暂无可对比数据", "需要至少一个已确认业务日。");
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

function renderAnalyticsSegmentCards(segments) {
  const target = el("analytics-segment-cards");
  if (!target) return;
  target.textContent = "";
  PetrolAnalyticsUI.segmentCardsModel(segments).forEach((card) => {
    const node = card.available
      ? analyticsNode("button", `analytics-segment-card${analyticsV2.segment === card.key ? " active" : ""}`)
      : analyticsNode("div", "analytics-segment-card disabled");
    if (card.available) {
      node.type = "button";
      node.dataset.analyticsSegment = card.key;
    } else {
      node.setAttribute("aria-disabled", "true");
    }
    node.append(
      analyticsNode("strong", "", card.label),
      analyticsNode("span", "analytics-segment-count", card.available ? `${card.count} 位` : "未启用"),
      analyticsNode("small", "", card.message || "暂无说明"),
    );
    target.appendChild(node);
  });
}

function renderAnalyticsTemporary(payload) {
  const target = el("analytics-temporary");
  if (!target) return;
  const observation = payload.temporary_observations || {};
  const dates = Array.isArray(observation.dates) ? observation.dates : [];
  if (!dates.length) {
    analyticsSetState(target, "analytics-temporary", "empty-state", "没有未确认业务日数据", observation.message || "未确认数据会在这里单独展示。");
    return;
  }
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
  renderAnalyticsQuality(payload);
  renderAnalyticsSummary(payload);
  renderAnalyticsComparison(payload);
  renderAnalyticsInsights(payload);
  renderAnalyticsSegmentCards(payload.customer_segments || null);
  renderAnalyticsTemporary(payload);
}

function renderAnalyticsCustomersLoading() {
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "正在加载客户名单…";
  analyticsSetState(el("analytics-customer-list"), "analytics-customer-list", "empty-state", "正在加载", "客户名单读取中。");
}

function renderAnalyticsCustomersError(error) {
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "客户名单加载失败";
  const list = el("analytics-customer-list");
  if (list) {
    analyticsSetState(list, "analytics-customer-list", "empty-state", "客户名单加载失败", friendlyErrorMessage(error));
    list.appendChild(analyticsRetryButton("customers"));
  }
}

function renderAnalyticsCustomers(payload) {
  const list = el("analytics-customer-list");
  if (!list) return;
  const items = Array.isArray(payload.items) ? payload.items : [];
  const total = Number(payload.total || 0);
  analyticsV2.total = total;
  analyticsV2.page = Number(payload.page || analyticsV2.page);
  if (el("analytics-customers-status")) {
    el("analytics-customers-status").textContent = total ? `共 ${total} 位可识别客户 · 截止 ${payload.cutoff || "—"} · 已脱敏` : "没有符合条件的客户";
  }
  if (!items.length) {
    analyticsSetState(list, "analytics-customer-list", "empty-state", "没有符合条件的客户", "调整搜索或分类筛选后再试。");
  } else {
    list.className = "analytics-customer-list";
    list.textContent = "";
    items.forEach((item) => {
      const row = analyticsNode("button", "analytics-customer-row");
      row.type = "button";
      row.dataset.analyticsCustomerId = item.customer_id;
      const head = analyticsNode("span", "analytics-customer-head");
      head.appendChild(analyticsNode("strong", "", item.customer_id));
      (item.segments || []).forEach((segment) => {
        head.appendChild(analyticsNode("i", "analytics-segment-chip", PetrolAnalyticsUI.segmentLabel(segment)));
      });
      const stats = analyticsNode(
        "span",
        "analytics-customer-stats",
        `${Number(item.orders || 0)} 单 · 活跃 ${Number(item.active_days || 0)} 天 · 累计实收 ${money.format(Number(item.fuel_paid_amount || 0))} 元 · 最近消费 ${item.last_business_date || "—"}`,
      );
      row.append(head, stats);
      list.appendChild(row);
    });
  }
  const pages = PetrolAnalyticsUI.pageCount(total, analyticsV2.pageSize);
  if (el("analytics-page-info")) el("analytics-page-info").textContent = `第 ${analyticsV2.page} / ${pages} 页 · 共 ${total} 位客户`;
  if (el("analytics-prev-page")) el("analytics-prev-page").disabled = analyticsV2.page <= 1;
  if (el("analytics-next-page")) el("analytics-next-page").disabled = analyticsV2.page >= pages;
}

function loadAnalyticsCustomers() {
  renderAnalyticsCustomersLoading();
  const scope = analyticsBeginScope("customers");
  fetchJson(`/api/analytics/customers?${PetrolAnalyticsUI.buildCustomersQuery(analyticsV2)}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "customers", scope.token)) return;
      renderAnalyticsCustomers(payload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "customers", scope.token)) return;
      renderAnalyticsCustomersError(error);
    });
}

function loadAnalyticsView() {
  if (!document.querySelector('[data-view="analytics"]')) return;
  ensureAnalyticsControls();
  const daySelect = el("business-day-select");
  analyticsV2.cutoff = (daySelect && daySelect.value) || activeBusinessDate || "";
  renderAnalyticsLoading();
  const scope = analyticsBeginScope("overview");
  const query = PetrolAnalyticsUI.buildOverviewQuery(analyticsV2);
  fetchJson(`/api/analytics/overview${query ? `?${query}` : ""}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "overview", scope.token)) return;
      renderAnalyticsOverview(payload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "overview", scope.token)) return;
      renderAnalyticsOverviewError(error);
    });
  loadAnalyticsCustomers();
}

function ensureAnalyticsControls() {
  if (analyticsControlsReady) return;
  analyticsControlsReady = true;
  const segmentFilter = el("analytics-segment-filter");
  if (segmentFilter) {
    PetrolAnalyticsUI.SEGMENTS.forEach((segment) => {
      const option = document.createElement("option");
      option.value = segment.key;
      option.textContent = segment.label;
      segmentFilter.appendChild(option);
    });
    segmentFilter.addEventListener("change", () => {
      PetrolAnalyticsUI.setFilter(analyticsV2, { segment: segmentFilter.value });
      loadAnalyticsCustomers();
    });
  }
  const sortBy = el("analytics-sort-by");
  if (sortBy) {
    PetrolAnalyticsUI.SORT_OPTIONS.forEach((option) => {
      const node = document.createElement("option");
      node.value = option.value;
      node.textContent = option.label;
      sortBy.appendChild(node);
    });
    sortBy.value = analyticsV2.sortBy;
    sortBy.addEventListener("change", () => {
      PetrolAnalyticsUI.setFilter(analyticsV2, { sortBy: sortBy.value });
      loadAnalyticsCustomers();
    });
  }
  const sortOrder = el("analytics-sort-order");
  if (sortOrder) {
    sortOrder.addEventListener("change", () => {
      PetrolAnalyticsUI.setFilter(analyticsV2, { sortOrder: sortOrder.value });
      loadAnalyticsCustomers();
    });
  }
  const search = el("analytics-search");
  if (search) {
    search.addEventListener("input", () => {
      clearTimeout(analyticsSearchTimer);
      analyticsSearchTimer = setTimeout(() => {
        PetrolAnalyticsUI.setFilter(analyticsV2, { search: search.value });
        loadAnalyticsCustomers();
      }, 300);
    });
  }
  if (el("analytics-prev-page")) {
    el("analytics-prev-page").addEventListener("click", () => {
      PetrolAnalyticsUI.setPage(analyticsV2, analyticsV2.page - 1);
      loadAnalyticsCustomers();
    });
  }
  if (el("analytics-next-page")) {
    el("analytics-next-page").addEventListener("click", () => {
      PetrolAnalyticsUI.setPage(analyticsV2, analyticsV2.page + 1);
      loadAnalyticsCustomers();
    });
  }
}

// ----- 客户详情抽屉 -----
function analyticsDrawerIsOpen() {
  const drawer = el("analytics-customer-drawer");
  return Boolean(drawer && drawer.classList.contains("open"));
}

function renderAnalyticsDrawerLoading() {
  const body = el("analytics-drawer-body");
  if (!body) return;
  body.textContent = "";
  body.append(analyticsNode("strong", "", "正在加载客户详情"), analyticsNode("p", "field-hint", "读取该客户的消费、偏好与标签依据。"));
}

function analyticsDetailRow(label, value) {
  const row = analyticsNode("div", "analytics-detail-row");
  row.append(analyticsNode("span", "", label), analyticsNode("strong", "", value));
  return row;
}

function renderAnalyticsPhoneRow(container, detail) {
  const row = analyticsNode("div", "analytics-detail-row analytics-phone-row");
  row.appendChild(analyticsNode("span", "", "手机号"));
  const value = analyticsNode("strong", "analytics-phone-value", "已保护");
  row.appendChild(value);
  const hasPhone = Boolean(detail.data_completeness && detail.data_completeness.has_phone);
  if (hasPhone) {
    const button = analyticsNode("button", "text-button", "查看完整手机号");
    button.type = "button";
    button.id = "analytics-reveal-phone";
    row.appendChild(button);
  } else {
    row.appendChild(analyticsNode("small", "", "订单中未记录手机号"));
  }
  container.appendChild(row);
}

function renderAnalyticsRevealedPhone() {
  const value = document.querySelector(".analytics-phone-value");
  if (value && analyticsV2.revealedPhone) value.textContent = analyticsV2.revealedPhone;
  const button = el("analytics-reveal-phone");
  if (button) button.remove();
  const row = document.querySelector(".analytics-phone-row");
  if (row && analyticsV2.revealedPhone) {
    row.appendChild(analyticsNode("small", "", "仅本次显示；关闭详情、切换站点或授权超时后自动清除"));
  }
}

function clearAnalyticsRevealedPhoneDisplay() {
  analyticsV2.revealedPhone = "";
  const value = document.querySelector(".analytics-phone-value");
  if (value) value.textContent = "已保护";
}

function renderAnalyticsCustomerDetail(detail) {
  const body = el("analytics-drawer-body");
  if (!body) return;
  if (el("analytics-drawer-subtitle")) el("analytics-drawer-subtitle").textContent = detail.customer_id || "脱敏标识";
  body.textContent = "";

  const tagSection = analyticsNode("section", "analytics-detail-section");
  tagSection.appendChild(analyticsNode("h3", "", "标签与入选依据"));
  const tags = analyticsNode("div", "analytics-detail-tags");
  (detail.segments || []).forEach((segment) => tags.appendChild(analyticsNode("i", "analytics-segment-chip", PetrolAnalyticsUI.segmentLabel(segment))));
  if (!(detail.segments || []).length) tags.appendChild(analyticsNode("span", "", "未进入任何分类"));
  tagSection.appendChild(tags);
  const reasons = detail.segment_reasons || {};
  Object.keys(reasons).forEach((key) => tagSection.appendChild(analyticsNode("p", "analytics-detail-reason", reasons[key])));
  body.appendChild(tagSection);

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

  const preferenceSection = analyticsNode("section", "analytics-detail-section");
  preferenceSection.appendChild(analyticsNode("h3", "", "偏好"));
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

  const qualitySection = analyticsNode("section", "analytics-detail-section");
  qualitySection.appendChild(analyticsNode("h3", "", "数据完整性"));
  const completeness = detail.data_completeness || {};
  qualitySection.append(
    analyticsDetailRow("手机号记录", completeness.has_phone ? "有（受保护）" : "无"),
    analyticsDetailRow("加油卡记录", completeness.has_card ? "有（脱敏）" : "无"),
    analyticsDetailRow("车牌记录", completeness.has_plate ? "有（脱敏）" : "无"),
    analyticsDetailRow("分析截止业务日", completeness.cutoff || "—"),
    analyticsDetailRow("客户识别覆盖率", completeness.identified_coverage_rate == null ? "—" : `${(Number(completeness.identified_coverage_rate) * 100).toFixed(2)}%`),
  );
  renderAnalyticsPhoneRow(qualitySection, detail);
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

function openAnalyticsCustomerDrawer(customerId) {
  if (!customerId) return;
  analyticsV2.selectedCustomerId = customerId;
  analyticsV2.revealedPhone = "";
  analyticsCustomerTrigger = document.activeElement;
  const drawer = el("analytics-customer-drawer");
  const backdrop = el("analytics-drawer-backdrop");
  if (drawer) {
    drawer.classList.add("open");
    drawer.setAttribute("aria-hidden", "false");
  }
  if (backdrop) {
    backdrop.classList.add("open");
    backdrop.setAttribute("aria-hidden", "false");
  }
  renderAnalyticsDrawerLoading();
  if (el("analytics-drawer-subtitle")) el("analytics-drawer-subtitle").textContent = customerId;
  const closeButton = el("analytics-drawer-close");
  if (closeButton) closeButton.focus();
  const scope = analyticsBeginScope("detail");
  const query = analyticsV2.cutoff ? `?cutoff=${encodeURIComponent(analyticsV2.cutoff)}` : "";
  fetchJson(`/api/analytics/customers/${encodeURIComponent(customerId)}${query}`, scope.options)
    .then((payload) => {
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "detail", scope.token)) return;
      if (payload.customer_id !== analyticsV2.selectedCustomerId) return;
      renderAnalyticsCustomerDetail(payload);
    })
    .catch((error) => {
      if (analyticsIsAbort(error)) return;
      if (!PetrolAnalyticsUI.isCurrentRequest(analyticsV2, "detail", scope.token)) return;
      const body = el("analytics-drawer-body");
      if (body) {
        body.textContent = "";
        body.append(analyticsNode("strong", "", "客户详情加载失败"), analyticsNode("p", "field-hint", friendlyErrorMessage(error)));
      }
    });
}

function closeAnalyticsCustomerDrawer() {
  if (!analyticsDrawerIsOpen()) return;
  const drawer = el("analytics-customer-drawer");
  const backdrop = el("analytics-drawer-backdrop");
  if (drawer) {
    drawer.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
  }
  if (backdrop) {
    backdrop.classList.remove("open");
    backdrop.setAttribute("aria-hidden", "true");
  }
  // 关闭即清：手机号原值只保留在内存状态里，随详情关闭立即清除。
  analyticsV2.revealedPhone = "";
  analyticsV2.selectedCustomerId = "";
  PetrolAnalyticsUI.beginRequest(analyticsV2, "detail");
  if (analyticsCustomerTrigger && document.contains(analyticsCustomerTrigger) && typeof analyticsCustomerTrigger.focus === "function") {
    analyticsCustomerTrigger.focus();
  }
  analyticsCustomerTrigger = null;
}

function analyticsFocusableElements(container) {
  if (!container) return [];
  return Array.from(container.querySelectorAll("button, input, select, textarea, [href], [tabindex]"))
    .filter((node) => !node.disabled && !node.hidden && !node.closest("[hidden]"));
}

function trapAnalyticsFocus(event, container, isOpen) {
  if (event.key !== "Tab" || !isOpen()) return;
  const elements = analyticsFocusableElements(container);
  if (!elements.length) {
    event.preventDefault();
    if (container) container.focus();
    return;
  }
  const currentIndex = elements.indexOf(document.activeElement);
  const atFirst = currentIndex <= 0;
  const atLast = currentIndex === -1 || currentIndex === elements.length - 1;
  if ((event.shiftKey && atFirst) || (!event.shiftKey && atLast)) {
    event.preventDefault();
    const next = PetrolAnalyticsUI.nextFocusIndex(currentIndex, elements.length, event.shiftKey);
    elements[Math.max(0, next)].focus();
  }
}

function trapAnalyticsDrawerFocus(event) {
  trapAnalyticsFocus(event, el("analytics-customer-drawer"), analyticsDrawerIsOpen);
}

// ----- 站长 PIN 验证与受控手机号查看 -----
function analyticsPinIsOpen() {
  const dialog = el("analytics-pin-dialog");
  return Boolean(dialog && !dialog.hidden);
}

function setAnalyticsPinStatus(message) {
  const status = el("analytics-pin-status");
  if (status) status.textContent = message || "";
}

function setAnalyticsPinMode(mode) {
  analyticsPinMode = mode === "setup" ? "setup" : "verify";
  if (el("analytics-pin-title")) el("analytics-pin-title").textContent = analyticsPinMode === "setup" ? "首次设置站长 PIN" : "站长 PIN 验证";
  if (el("analytics-pin-description")) {
    el("analytics-pin-description").textContent = analyticsPinMode === "setup"
      ? "查看客户手机号前需要先设置 6 位数字 PIN；忘记 PIN 只能由本机管理员重置，请妥善保管。"
      : "查看完整手机号需要站长 PIN 二次验证；验证成功后短时有效，超时、切换站点或退出后需重新验证。";
  }
  if (el("analytics-pin-confirm-row")) el("analytics-pin-confirm-row").hidden = analyticsPinMode !== "setup";
  if (el("analytics-pin-submit")) el("analytics-pin-submit").textContent = analyticsPinMode === "setup" ? "设置并验证" : "验证";
}

function openAnalyticsPinDialog(message) {
  analyticsPinTrigger = document.activeElement;
  const dialog = el("analytics-pin-dialog");
  const backdrop = el("analytics-pin-backdrop");
  if (!dialog || !backdrop) return;
  dialog.hidden = false;
  backdrop.hidden = false;
  if (el("analytics-pin-input")) el("analytics-pin-input").value = "";
  if (el("analytics-pin-confirm")) el("analytics-pin-confirm").value = "";
  if (el("analytics-pin-submit")) el("analytics-pin-submit").disabled = false;
  setAnalyticsPinStatus(message || "");
  setAnalyticsPinMode("verify");
  fetchJson("/api/security/pin/status")
    .then((status) => {
      if (!analyticsPinIsOpen()) return;
      if (status.locked) {
        setAnalyticsPinStatus(`连续输错次数过多，PIN 已锁定至 ${status.locked_until}，请稍后再试。`);
        if (el("analytics-pin-submit")) el("analytics-pin-submit").disabled = true;
        return;
      }
      setAnalyticsPinMode(status.configured ? "verify" : "setup");
    })
    .catch(() => {
      if (analyticsPinIsOpen()) setAnalyticsPinStatus("无法读取 PIN 状态，请稍后重试。");
    });
  setTimeout(() => {
    if (analyticsPinIsOpen() && el("analytics-pin-input")) el("analytics-pin-input").focus();
  }, 0);
}

function closeAnalyticsPinDialog() {
  if (!analyticsPinIsOpen()) return;
  const dialog = el("analytics-pin-dialog");
  const backdrop = el("analytics-pin-backdrop");
  if (dialog) dialog.hidden = true;
  if (backdrop) backdrop.hidden = true;
  if (el("analytics-pin-input")) el("analytics-pin-input").value = "";
  if (el("analytics-pin-confirm")) el("analytics-pin-confirm").value = "";
  setAnalyticsPinStatus("");
  analyticsPinBusy = false;
  if (analyticsPinTrigger && document.contains(analyticsPinTrigger) && typeof analyticsPinTrigger.focus === "function") {
    analyticsPinTrigger.focus();
  }
  analyticsPinTrigger = null;
}

function trapAnalyticsPinFocus(event) {
  trapAnalyticsFocus(event, el("analytics-pin-dialog"), analyticsPinIsOpen);
}

function scheduleAnalyticsPinExpiry(expiresInSeconds) {
  clearTimeout(analyticsPinExpiryTimer);
  const ttl = Number(expiresInSeconds);
  if (!Number.isFinite(ttl) || ttl <= 0) return;
  analyticsPinExpiryTimer = setTimeout(() => {
    PetrolAnalyticsUI.clearPinAuthorization(analyticsV2);
    clearAnalyticsRevealedPhoneDisplay();
  }, ttl * 1000);
}

async function submitAnalyticsPin() {
  if (analyticsPinBusy) return;
  const pin = (el("analytics-pin-input") && el("analytics-pin-input").value || "").trim();
  if (!/^\d{6}$/.test(pin)) {
    setAnalyticsPinStatus("PIN 必须是 6 位数字。");
    return;
  }
  if (analyticsPinMode === "setup" && pin !== (el("analytics-pin-confirm") && el("analytics-pin-confirm").value || "").trim()) {
    setAnalyticsPinStatus("两次输入的 PIN 不一致。");
    return;
  }
  analyticsPinBusy = true;
  if (el("analytics-pin-submit")) el("analytics-pin-submit").disabled = true;
  try {
    if (analyticsPinMode === "setup") {
      await fetchJson("/api/security/pin/setup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin }),
      });
    }
    const payload = await fetchJson("/api/security/pin/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pin }),
    });
    PetrolAnalyticsUI.applyPinAuthorization(analyticsV2, payload.token, payload.expires_in, Date.now());
    scheduleAnalyticsPinExpiry(payload.expires_in);
    closeAnalyticsPinDialog();
    await revealAnalyticsPhone();
  } catch (error) {
    if (error.status === 409) {
      setAnalyticsPinMode("setup");
      setAnalyticsPinStatus(friendlyErrorMessage(error));
    } else if (error.status === 423) {
      setAnalyticsPinStatus(friendlyErrorMessage(error));
      if (el("analytics-pin-submit")) el("analytics-pin-submit").disabled = true;
    } else {
      setAnalyticsPinStatus(friendlyErrorMessage(error));
    }
  } finally {
    analyticsPinBusy = false;
    if (analyticsPinIsOpen() && el("analytics-pin-submit") && el("analytics-pin-submit").textContent) {
      // 锁定状态下保持禁用，其余情况恢复可点
      if (!/锁定/.test(el("analytics-pin-status").textContent || "")) el("analytics-pin-submit").disabled = false;
    }
  }
}

async function startAnalyticsPhoneReveal() {
  if (!analyticsV2.selectedCustomerId) return;
  if (!PetrolAnalyticsUI.isPinAuthorized(analyticsV2, Date.now())) {
    PetrolAnalyticsUI.clearPinAuthorization(analyticsV2);
    openAnalyticsPinDialog();
    return;
  }
  await revealAnalyticsPhone();
}

async function revealAnalyticsPhone() {
  const button = el("analytics-reveal-phone");
  if (button) {
    button.disabled = true;
    button.textContent = "查询中…";
  }
  try {
    const payload = await fetchJson(`/api/analytics/customers/${encodeURIComponent(analyticsV2.selectedCustomerId)}/phone/reveal`, {
      method: "POST",
      headers: { Authorization: `Bearer ${analyticsV2.pinToken}` },
    });
    analyticsV2.revealedPhone = payload.phone || "";
    renderAnalyticsRevealedPhone();
    logOperation("查看客户手机号", `客户 ${payload.customer_id || analyticsV2.selectedCustomerId}`);
  } catch (error) {
    if (error.status === 401) {
      // 授权失效：清空本地 token 与手机号，引导重新验证。
      PetrolAnalyticsUI.clearPinAuthorization(analyticsV2);
      clearAnalyticsRevealedPhoneDisplay();
      openAnalyticsPinDialog(friendlyErrorMessage(error));
      return;
    }
    if (button) {
      button.disabled = false;
      button.textContent = "查看完整手机号";
    }
    toastError("手机号查询失败：", error);
  }
}

// 站点切换：中止在途请求、撤销 PIN 授权、清空名单/详情/手机号原值。
function resetAnalyticsForStationSwitch() {
  const token = analyticsV2.pinToken;
  analyticsAbortAll();
  clearTimeout(analyticsPinExpiryTimer);
  if (token) {
    fetchJson("/api/security/pin/authorization", {
      method: "DELETE",
      headers: { Authorization: `Bearer ${token}` },
    }).catch(() => {});
  }
  PetrolAnalyticsUI.applyStationSwitch(analyticsV2);
  closeAnalyticsPinDialog();
  closeAnalyticsCustomerDrawer();
  const search = el("analytics-search");
  if (search) search.value = "";
  const segmentFilter = el("analytics-segment-filter");
  if (segmentFilter) segmentFilter.value = "";
  renderAnalyticsLoading();
  if (el("analytics-customers-status")) el("analytics-customers-status").textContent = "站点已切换";
  analyticsSetState(el("analytics-customer-list"), "analytics-customer-list", "empty-state", "站点已切换", "客户名单已清空，正在读取新站点数据。");
  if (el("analytics-page-info")) el("analytics-page-info").textContent = "第 1 页";
}

async function generateReports() {
  if (!activeBusinessDate) {
    setMessage("warning", "请先上传或选择一个业务日。");
    return;
  }
  const shift_input = collectShiftInput();
  const mode = "formal";
  const payload = await fetchJson("/api/reports/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ business_date: activeBusinessDate, mode, shift_input }),
  });
  triggerReportDownloads(payload);
  await loadReportHistory();
  forcedWorkflowStep = null;
  await loadDashboardDay(activeBusinessDate);
  setMessage("success", `${mode === "formal" ? "正式" : "预览"}报表已生成：${payload.archive?.absolute_dir || ""}`);
  showToast("success", "报表已生成并开始下载。");
}

function triggerReportDownloads(payload) {
  (payload.files || []).forEach((file) => {
    const link = document.createElement("a");
    link.href = file.download_url || `/api/reports/download/${uploadId}/${encodeURIComponent(file.filename)}`;
    link.download = file.filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    link.remove();
  });
}

async function loadReportHistory() {
  try {
    renderReportHistory(await fetchJson("/api/reports/history"));
  } catch {
    renderReportHistory({ batches: [] });
  }
}

function renderReportHistory(payload) {
  const target = el("report-history");
  if (!target) return;
  const batches = payload.batches || [];
  if (!batches.length) {
    target.className = "history-list empty-state";
    target.innerHTML = `<strong>暂无报表记录</strong><span>生成报表后将在这里按日期展示。</span>`;
    return;
  }
  target.className = "history-list";
  target.innerHTML = batches.map((row) => {
    const files = row.files || [];
    return `<article class="history-row">
      <div><strong>${row.filename || row.upload_id || "订单明细"}</strong><span>${row.created_at || ""}</span><small>${row.folder || ""}</small></div>
      <div>${files.map((file) => `<a class="download-pill" href="${file.download_url || `/api/reports/download/${row.upload_id}/${encodeURIComponent(file.filename)}`}">${file.label || file.filename}</a>`).join("")}</div>
    </article>`;
  }).join("");
}

async function loadOperationLogs() {
  try {
    const payload = await fetchJson("/api/logs");
    const target = el("operation-log");
    if (!target) return;
    const logs = payload.logs || [];
    if (!logs.length) {
      target.className = "simple-table empty-state";
      target.innerHTML = `<strong>暂无操作记录</strong><span>文件上传、报表生成等关键动作会记录在这里。</span>`;
      return;
    }
    target.className = "simple-table";
    target.innerHTML = logs.map((row) => `<div><strong>${row.action || row.title || "操作"}</strong><span>${row.detail || row.created_at || ""}</span></div>`).join("");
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
    ? `已有 ${invalidated} 个旧报表批次标记为失效；`
    : "没有旧报表需要标记失效；";
  return `业务日已回到待上传班报状态；${reportStatus}必须重新上传班报，或明确跳过班报后重新生成报表。`;
}

function deletionSuccessMessage(payload) {
  if (payload.kind === "shift_report") {
    return `已删除班报导入记录「${payload.filename}」。${shiftReportDeletionStatus(payload)}`;
  }
  const removed = payload.deleted_orders != null ? `，移除 ${payload.deleted_orders} 条订单` : "";
  return `已删除订单导入记录「${payload.filename}」${removed}。`;
}

function confirmBatchDeletion(batch) {
  const counts = batch.order_counts || {};
  const flags = batch.day_flags || {};
  const days = batch.business_dates || [];
  if (batch.kind === "shift_report") {
    return window.confirm([
      `确定删除班报导入记录「${batch.filename}」？`,
      `业务日：${days.join("、") || "无"}`,
      "删除后该业务日回到待上传班报状态。若有旧报表，将标记为失效；必须重新上传班报，或明确跳过班报后重新生成报表。",
      "这里只删除导入记录，不会删除本机中的原始 Excel 文件。",
    ].join("\n"));
  }
  const flaggedDays = days.filter((day) => flags[day]?.has_shift || flags[day]?.has_reports);
  const lines = [
    `确定删除订单导入记录「${batch.filename}」？`,
    `覆盖业务日：${days.join("、") || "无"}`,
    `订单总数：${counts.total || 0}（油品 ${counts.fuel || 0} / 充值 ${counts.recharge || 0} / 便利店 ${counts.store || 0}）`,
  ];
  if (flaggedDays.length) {
    lines.push(`⚠ 警告：业务日 ${flaggedDays.join("、")} 已有交接班/报表数据，删除订单后需重新生成报表！`);
  }
  lines.push("这里只删除数据库中的订单记录，不会删除本机中的原始 Excel 文件。");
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
  const caliberNote = hasReturned ? "净销量=毛走字−回罐补录" : "回罐未补录，净销量=毛走字";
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
        ${caliberCard("回罐补录", hasReturned ? `${money.format(returnedTotal)} 升` : "未补录")}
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
    <section class="module-card">
      <div class="panel-heading"><h2>回罐与交接补录</h2><span>按油品补录回罐升数；保存后净销量与报表口径自动更新</span></div>
      <div class="supplement-inline-grid">
        <label>92# 回罐升数<input id="return-oil-92" type="number" min="0" step="0.01" inputmode="decimal" value="${escapeAttribute(returnOilValue("92#"))}" /></label>
        <label>95# 回罐升数<input id="return-oil-95" type="number" min="0" step="0.01" inputmode="decimal" value="${escapeAttribute(returnOilValue("95#"))}" /></label>
        <label>0# 回罐升数<input id="return-oil-0" type="number" min="0" step="0.01" inputmode="decimal" value="${escapeAttribute(returnOilValue("0#"))}" /></label>
        <label>交班现金<input id="shift-cash-actual" type="number" min="0" step="0.01" inputmode="decimal" value="${escapeAttribute(data.cash_actual ?? "")}" /></label>
        <label>交接人<input id="shift-handover-person" type="text" value="${escapeAttribute(data.handover_person || "")}" /></label>
        <label>签字备注<input id="shift-handover-note" type="text" value="${escapeAttribute(data.note || "")}" /></label>
        <label>补录人<input id="return-oil-recorded-by" type="text" value="${escapeAttribute(supplement?.recorded_by || "")}" /></label>
      </div>
      <div class="supplement-actions">
        <button id="save-return-oil-supplement" class="primary-button" type="button">保存补录</button>
        <span id="return-oil-save-feedback" class="tank-save-feedback" role="status" aria-live="polite">${supplement ? `已保存：${supplement.updated_at || ""}，补录人 ${supplement.recorded_by || "未填写"}。` : ""}</span>
      </div>
    </section>
    <details class="module-card tank-supplement">
      <summary>油罐手工补录（罐号映射以系统设置为准）</summary>
      <div id="tank-entry-rows"></div>
      <div class="tank-save-bar"><button id="save-tank-entry" class="primary-button" type="button">保存油罐录入</button><span id="tank-save-feedback" class="tank-save-feedback" role="status" aria-live="polite"></span></div>
    </details>
  `;
  renderReconciliation(payload.reconciliation || [], "shift-reconciliation-list");
  renderTankEntryRows();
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

function renderTankEntryRows() {
  const target = el("tank-entry-rows");
  if (!target) return;
  target.innerHTML = `<div class="selected-gun-table-head"><span>罐号</span><span>品种</span><span>接班油水总高</span><span>接班水高</span><span>接班净油升数</span><span>原发进油升数</span><span>站内移库</span><span>交班油水总高</span><span>交班净油升数</span></div>${tankRecords.map((row) => `<div class="selected-gun-row tank-row"><strong>${row.tank_no}号罐<small>${row.oil}</small></strong>${["opening_total_height", "opening_water_height", "opening_liters", "incoming_liters", "transfer_liters", "closing_total_height", "closing_liters"].map((field) => `<input data-tank-no="${row.tank_no}" data-tank-oil="${row.oil}" data-tank-field="${field}" value="${row[field] ?? ""}" inputmode="decimal" />`).join("")}</div>`).join("")}`;
}

function collectShiftInput() {
  return {
    station_name: el("station-select")?.value || "盈曦建北加油站",
    cash_actual: nullableNumber(el("shift-cash-actual")?.value),
    tank_rows: tankRecords,
  };
}

function bindEvents() {
  document.querySelectorAll("[data-target-view]").forEach((button) => {
    button.addEventListener("click", (event) => {
      const target = event.currentTarget?.dataset?.targetView;
      if (target) showView(target);
    });
  });
  document.addEventListener("click", async (event) => {
    const nav = event.target.closest("[data-target-view]");
    if (nav) showView(nav.dataset.targetView);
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
    if (event.target.closest("#workflow-show-full-shift")) {
      var shiftDetail = el("workflow-shift-detail");
      if (shiftDetail) shiftDetail.hidden = false;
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
    if (event.target.closest("#workflow-generate-reports")) {
      withButtonLoading(el("workflow-generate-reports"), generateReports).catch(function handle(error) {
        toastError("报表生成失败：", error);
      });
    }
    const completedReportDownload = event.target.closest("[data-report-download]");
    if (completedReportDownload) triggerDownload(completedReportDownload.dataset.reportDownload);
    if (event.target.closest("#completed-download-all") || event.target.closest("#workflow-download-existing")) {
      downloadCompletedReportBatch();
    }
    if (event.target.closest("#completed-regenerate")) {
      forcedWorkflowStep = 5;
      renderTodayWorkspace(latestBusinessDayPayload);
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
    const trendChip = event.target.closest("[data-trend-series]");
    if (trendChip) {
      activeTrendSeries = trendChip.dataset.trendSeries;
      renderTrendChart(latestBusinessDayPayload?.analytics, latestSummary);
    }
    if (event.target.closest("#top-generate-reports")) {
      withButtonLoading(el("top-generate-reports"), generateReports).catch((error) => {
        setMessage("error", error.message);
        toastError("报表生成失败：", error);
      });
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
      showChartDetail(segmentType, alreadyActive ? null : segmentIndex);
    } else {
      const chart = event.target.closest("[data-chart-detail]");
      if (chart) showChartDetail(chart.dataset.chartDetail);
    }
    if (event.target.closest("#chart-detail-backdrop") || event.target.closest("#chart-detail-close")) closeChartDetail();
    const analyticsSegmentCard = event.target.closest("[data-analytics-segment]");
    if (analyticsSegmentCard) {
      // 再点同一卡片取消筛选；流失关注等不可用分类不渲染为可点卡片。
      const key = analyticsSegmentCard.dataset.analyticsSegment;
      PetrolAnalyticsUI.setFilter(analyticsV2, { segment: analyticsV2.segment === key ? "" : key });
      const segmentFilter = el("analytics-segment-filter");
      if (segmentFilter) segmentFilter.value = analyticsV2.segment;
      loadAnalyticsCustomers();
    }
    const analyticsCustomer = event.target.closest("[data-analytics-customer-id]");
    if (analyticsCustomer) openAnalyticsCustomerDrawer(analyticsCustomer.dataset.analyticsCustomerId);
    if (event.target.closest("#analytics-drawer-close") || event.target.closest("#analytics-drawer-backdrop")) closeAnalyticsCustomerDrawer();
    const analyticsRetry = event.target.closest("[data-analytics-retry]");
    if (analyticsRetry) {
      if (analyticsRetry.dataset.analyticsRetry === "customers") loadAnalyticsCustomers();
      else loadAnalyticsView();
    }
    if (event.target.closest("#analytics-reveal-phone")) {
      startAnalyticsPhoneReveal().catch((error) => toastError("手机号查询失败：", error));
    }
    if (event.target.closest("#analytics-pin-close") || event.target.closest("#analytics-pin-cancel") || event.target.closest("#analytics-pin-backdrop")) closeAnalyticsPinDialog();
    if (event.target.closest("#analytics-pin-submit")) {
      submitAnalyticsPin().catch((error) => setAnalyticsPinStatus(friendlyErrorMessage(error)));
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
    if (analyticsPinIsOpen()) {
      trapAnalyticsPinFocus(event);
      if (event.key === "Escape") {
        event.preventDefault();
        closeAnalyticsPinDialog();
      }
      if (event.key === "Enter" && !analyticsPinBusy) {
        event.preventDefault();
        submitAnalyticsPin().catch((error) => setAnalyticsPinStatus(friendlyErrorMessage(error)));
      }
      return;
    }
    if (analyticsDrawerIsOpen()) {
      trapAnalyticsDrawerFocus(event);
      if (event.key === "Escape") {
        event.preventDefault();
        closeAnalyticsCustomerDrawer();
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
    if (event.key === "Enter" || event.key === " ") {
      const chart = event.target.closest("[data-chart-detail]");
      if (chart && !event.target.closest("[data-segment-index]")) {
        event.preventDefault();
        showChartDetail(chart.dataset.chartDetail);
      }
    }
  });
  window.addEventListener("pagehide", () => {
    if (smartImportPreview && !smartImportCommitted && !smartImportCommitting) cancelSmartImportPreview();
  });
  el("business-day-select")?.addEventListener("change", (event) => {
    loadDashboardDay(event.target.value).catch((error) => setMessage("error", `业务日切换失败：${error.message}`));
    // 经营分析严格截止所选业务日：切日后若分析页打开则按新截止日重载。
    if (analyticsViewIsActive()) loadAnalyticsView();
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
