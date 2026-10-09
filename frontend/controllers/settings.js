import { settingsState, settingsActions } from "../settings-state.js";
export { settingsState };
import { shellState, resetStationScopedUi, el, updateGlobalNav, smartImportOwner, friendlyErrorMessage, toastError, invalidateTodayPriceDetailResolution, guardPreviewNavigation, operationLogRows, logOperation, fetchJson } from "./shell.js";
import { cancelSmartImportPreview } from "./imports.js";
import { loadCurrentDashboard, prepareStationDashboard } from "./today.js";
import { analyticsActiveView, loadAnalyticsDashboard, loadCustomerAnalysisView } from "./analysis.js";
import { PetrolOperationLog } from "../operation-log.js";
import { PetrolStationManagementList } from "../station-management-list.js";
import { PetrolSupplementEditor } from "../supplement-editor.js";
import { notify as showToast } from "../notifications.js";

export function setStationSwitchStatus(type, text) {
  updateGlobalNav({ switchStatusType: type || "", switchStatusText: text || "" });
}

export function renderStationSwitcher(settings) {
  if (!settings) return;
  const stations = settings.stations || [];
  const active = settings.active_station || stations[0] || "";
  updateGlobalNav({ stations, activeStation: active, stationName: active });
}

export async function switchActiveStation(name) {
  const intentEpoch = ++shellState.stationSwitchIntentEpoch;
  const previous = settingsState.stationSettings && settingsState.stationSettings.active_station ? settingsState.stationSettings.active_station : "";
  const revertStationSelect = () => updateGlobalNav({ activeStation: previous });
  if (settingsState.rebuildBusinessDaysBusy) {
    revertStationSelect();
    showToast('warning', '订单重新归日正在保存，请完成后再切换站点。');
    return;
  }
  if (settingsState.stationSettingsSaving) {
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
  if (settingsState.stationSettingsDirty) {
    revertStationSelect();
    setStationSwitchStatus("warning", "请先保存或放弃站点配置，再切换站点。");
    showToast("warning", "请先保存或放弃站点配置，再切换站点。");
    return;
  }
  if (!name || name === previous) {
    if (shellState.stationSwitchInFlight) {
      // 切换进行中又选回旧站点：同样归位到在途目标，避免显示停在旧站点。
      updateGlobalNav({ activeStation: shellState.stationSwitchTarget });
      setStationSwitchStatus("warning", "站点切换进行中，请稍候再切换。");
    }
    return;
  }
  const navigationAllowed = await guardPreviewNavigation();
  if (intentEpoch !== shellState.stationSwitchIntentEpoch) return;
  if (!navigationAllowed) { revertStationSelect(); return; }
  // 预览尚未落库，切站前以旧站点上下文取消它，避免其后续提交到新站点。
  if (typeof smartImportOwner === "function") {
    const importOwner = smartImportOwner();
    if (importOwner && importOwner.hasPreview && importOwner.hasPreview()) {
      await cancelSmartImportPreview();
      if (intentEpoch !== shellState.stationSwitchIntentEpoch) return;
    }
  }
  if (shellState.stationSwitchInFlight) {
    // 服务端切换请求已在途后拒绝第二个 PUT，并保持下拉与在途目标一致。
    updateGlobalNav({ activeStation: shellState.stationSwitchTarget });
    setStationSwitchStatus("warning", "站点切换进行中，请稍候再切换。");
    return;
  }
  // 切站已通过守卫且即将提交：旧站点的快报决定不再可用。
  invalidateTodayPriceDetailResolution();
  // 自增切站代次：此后到达的站点 A 在途响应一律作废，不能覆盖站点 B 的界面。
  shellState.stationSwitchInFlight = true;
  shellState.stationSwitchTarget = name;
  updateGlobalNav({ stationSwitcherDisabled: true });
  shellState.stationSwitchEpoch += 1;
  try {
    setStationSwitchStatus("loading", `正在切换到 ${name} ...`);
    let response;
    let prepared;
    try {
      // Read the target using explicit headers. Keep this tab's old station and
      // day effective until the new primary data is ready and the CAS succeeds.
      const payload = await fetchJson("/api/settings/station", { stationName: name });
      prepared = await prepareStationDashboard(name);
      response = await fetchJson("/api/settings/active-station", {
        method: "PUT",
        headers: { "Content-Type": "application/json", "If-Match": String(payload.revision) },
        body: JSON.stringify({ name }),
      });
    } catch (error) {
      // 只有切换请求本身失败才回退下拉：此时服务端仍是原站点。
      revertStationSelect();
      setStationSwitchStatus("error", `站点切换失败：${error.message}`);
      // 补录编辑器若因用户选择“放弃修改”刚清空，应重新加载原站点原日期，避免停在空白不可保存状态。
      if (PetrolSupplementEditor && PetrolSupplementEditor.refreshCurrent) PetrolSupplementEditor.refreshCurrent();
      return;
    }
    // 服务端已是新站点；此后的渲染或数据刷新失败都不再回退站点归属，只提示手动刷新。
    try {
      settingsState.stationSettingsLoadEpoch += 1;
      settingsState.stationConfigurationRevision = response.revision;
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
    const results = [await loadCurrentDashboard(prepared)];
    const stationListReady = await stationListRefresh;
    await operationLogRefresh;
    // null 表示被更新的切换作废（连续切站）；仅统计仍属本次切换的结果。
    const settled = results.filter((result) => result !== null);
    if (!stationListReady) setStationSwitchStatus("warning", `已切换到站点 ${name}，但站点列表刷新失败，请手动刷新页面。`);
    if (settled.length && !settled.every(Boolean)) setStationSwitchStatus("warning", `已切换到站点 ${name}，但相关数据刷新失败，请手动刷新页面。`);
    // 只在新站点上下文准备完成后通知预览岛重新加载，避免将旧站点预览留在后台。
    if (results[0] !== null) {
      window.dispatchEvent(new CustomEvent("petrol:station-context-ready", {
        detail: { stationName: name, businessDate: shellState.activeBusinessDate || "" },
      }));
    }
    if (analyticsActiveView() === "analytics") loadAnalyticsDashboard();
    if (analyticsActiveView() === "customer-analysis") loadCustomerAnalysisView();
  } finally {
    shellState.stationSwitchInFlight = false;
    shellState.stationSwitchTarget = "";
    updateGlobalNav({ stationSwitcherDisabled: false });
  }
}

export function escapeAttribute(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function settingsMapRows(kind, rows) {
  if (settingsState.stationSettings) settingsState.stationSettings[kind === "gun" ? "gun_map" : "tank_map"] = rows;
}

export function setStationSettingsDirty(dirty) {
  settingsState.stationSettingsDirty = Boolean(dirty);

}

export function markStationSettingsDirty() {
  setStationSettingsDirty(true);
  const statusField = "status";
  settingsState[statusField] = "有未保存修改。保存后仅影响以后新导入订单的业务日归属。";
}

export function renderStationSettings(settings) {
  // 新设置状态会让旧站点列表响应失效；先用已知站点目录更新“当前”标记，
  // 随后再请求服务端的最新计数与活动状态。
  settingsState.stationListRequestEpoch += 1;
  settingsState.stationSettings = settings || null;
  if (!settingsState.stationSettings) return;
  syncStationListActive(settingsState.stationSettings.active_station || "");
  const density = settingsState.stationSettings.density || {};
  const thresholds = settingsState.stationSettings.thresholds || {};
  settingsState.form = {
    boundary: settingsState.stationSettings.business_day_boundary || "08:00",
    density92: density["92#"] ?? "", density95: density["95#"] ?? "", density0: density["0#"] ?? "",
    threshold: thresholds.tank_difference_liters ?? "",
    paymentMapping: Object.entries(settingsState.stationSettings.payment_mapping || {}).map(([keyword, target]) => `${keyword}=${target}`).join("\n"),
  };
  settingsMapRows("gun", settingsState.stationSettings.gun_map || []);
  settingsMapRows("tank", settingsState.stationSettings.tank_map || []);
  const statusField = "status";
  settingsState[statusField] = "当前配置仅影响此后新导入订单的业务日归属；已保存业务日和历史报表不变。";
  setStationSettingsDirty(false);
}

export function parsePaymentMapping(value) {
  return String(value || "").split("\n").reduce((mapping, line) => {
    const parts = line.split("=", 2);
    const keyword = parts[0] ? parts[0].trim() : "";
    const target = parts[1] ? parts[1].trim() : "";
    if (keyword && target) mapping[keyword] = target;
    return mapping;
  }, {});
}

export async function loadStationSettings() {
  const requestEpoch = ++settingsState.stationSettingsLoadEpoch;
  try {
    const payload = await fetchJson("/api/settings/station");
    if (requestEpoch !== settingsState.stationSettingsLoadEpoch) return Boolean(settingsState.stationSettings && settingsState.stationSettings.active_station);
    // 丢弃其他较早发出的设置读取，避免其晚响应覆盖刚接受的状态。
    settingsState.stationSettingsLoadEpoch += 1;
    settingsState.stationConfigurationRevision = payload.revision;
    renderStationSettings(payload.settings);
    if (PetrolSupplementEditor && PetrolSupplementEditor.syncInitialStation) {
      PetrolSupplementEditor.syncInitialStation(settingsState.stationSettings && settingsState.stationSettings.active_station || "");
    }
    renderStationSwitcher(payload.settings);
    await loadStationList();
    return true;
  } catch (error) {
    if (requestEpoch !== settingsState.stationSettingsLoadEpoch) return Boolean(settingsState.stationSettings && settingsState.stationSettings.active_station);
    const statusField = "status";
    settingsState[statusField] = `读取配置失败：${error.message}`;
    return Boolean(settingsState.stationSettings && settingsState.stationSettings.active_station);
  }
}

export function setStationManageStatus(text) {
  const statusField = "manageStatus";
  settingsState[statusField] = text || "";
}

export function renderStationManagement(rows) {
  const list = Array.isArray(rows) ? rows : [];
  settingsState.stationListSnapshot = list;
  const items = list.map((row) => ({
    name: row.station_name,
    active: Boolean(row.active),
    businessDayCount: Number(row.business_day_count || 0),
  }));
  PetrolStationManagementList.render(items);
}

export function syncStationListActive(activeStation) {
  if (!Array.isArray(settingsState.stationListSnapshot) || !settingsState.stationListSnapshot.length) return;
  renderStationManagement(settingsState.stationListSnapshot.map((row) => ({
    ...row,
    active: row.station_name === activeStation,
  })));
}

export async function loadStationList() {
  if (!el("station-manage-list")) return false;
  const requestEpoch = ++settingsState.stationListRequestEpoch;
  try {
    const payload = await fetchJson("/api/settings/stations");
    if (requestEpoch !== settingsState.stationListRequestEpoch) return false;
    const activeStation = settingsState.stationSettings && settingsState.stationSettings.active_station || "";
    const stations = payload.stations || [];
    renderStationManagement(stations.map((row) => ({
      ...row,
      active: activeStation ? row.station_name === activeStation : Boolean(row.active),
    })));
    return true;
  } catch (error) {
    if (requestEpoch !== settingsState.stationListRequestEpoch) return false;
    setStationManageStatus(`站点列表加载失败：${error.message}`);
    return false;
  }
}

export async function addStation() {
  const name = settingsState.newStationName.trim();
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
  const response = await fetchJson("/api/settings/stations", {
    method: "POST",
    headers: { "Content-Type": "application/json", "If-Match": String(payload.revision) },
    body: JSON.stringify({ name }),
  });
  settingsState.stationSettingsLoadEpoch += 1;
  settingsState.stationConfigurationRevision = response.revision;
    renderStationSettings(response.settings);
  renderStationSwitcher(response.settings);
  settingsState.newStationName = "";
  setStationManageStatus(`已新增站点 ${name}。`);
  logOperation("新增站点", name);
  await loadStationList();
}

export async function deleteStation(name) {
  if (!name) return;
  if (!window.confirm(`确定删除站点「${name}」？仅删除配置，已有业务日数据的站点无法删除。`)) return;
  try {
    const response = await fetchJson(`/api/settings/stations/${encodeURIComponent(name)}`, { method: "DELETE", headers: { "If-Match": String(settingsState.stationConfigurationRevision) } });
    settingsState.stationSettingsLoadEpoch += 1;
    settingsState.stationConfigurationRevision = response.revision;
    renderStationSettings(response.settings);
    renderStationSwitcher(response.settings);
    setStationManageStatus(`已删除站点 ${name}。`);
    logOperation("删除站点", name);
    await loadStationList();
  } catch (error) {
    setStationManageStatus(error.message.includes("已有业务日数据") ? "该站点已有业务日数据，无法删除" : `删除站点失败：${error.message}`);
  }
}

export async function openDataDir() {
  const result = await fetchJson("/api/system/open-data-dir", { method: "POST" });
  const statusField = "dataStatus";
  settingsState[statusField] = `数据目录已打开：${result.path}`;
  showToast("success", "已在本机文件管理器中打开数据目录。");
  logOperation("打开数据目录", result.path);
}

export async function createFullBackup() {
  const statusField = "dataStatus";
  settingsState.backupBusy = true;
  settingsState[statusField] = "正在创建并校验完整恢复点…";
  try {
    const result = await fetchJson("/api/system/create-full-backup", { method: "POST" });
    settingsState[statusField] = `完整恢复点已创建：${result.path}（${result.file_count} 个文件）`;
    showToast("success", "完整恢复点已创建并通过校验。");
  } finally {
    settingsState.backupBusy = false;
  }
}

export async function saveStationSettings() {
  if (!settingsState.stationSettings) await loadStationSettings();
  if (!settingsState.stationSettings) throw new Error("站点配置尚未加载完成。");
  settingsState.stationSettingsSaving = true;
  updateGlobalNav({ stationSwitcherDisabled: true });
  try {
    const form = settingsState.form;
    const settings = {
      ...settingsState.stationSettings,
      business_day_boundary: form.boundary,
      density: { "92#": Number(form.density92), "95#": Number(form.density95), "0#": Number(form.density0) },
      thresholds: { tank_difference_liters: Number(form.threshold) },
      payment_mapping: parsePaymentMapping(form.paymentMapping),
    };
    const response = await fetchJson("/api/settings/station", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "If-Match": String(settingsState.stationConfigurationRevision) },
      body: JSON.stringify({ settings }),
    });
    settingsState.stationSettingsLoadEpoch += 1;
    settingsState.stationConfigurationRevision = response.revision;
    renderStationSettings(response.settings);
    const statusField = "status";
    settingsState[statusField] = "站点配置已保存；新边界仅影响此后新导入订单的业务日归属，已保存业务日和历史报表不变。";
    showToast("success", "站点配置已保存。");
    await loadOperationLogs();
  } finally {
    settingsState.stationSettingsSaving = false;
    updateGlobalNav({ stationSwitcherDisabled: false });
  }
}

export async function discardStationSettings() {
  if (!settingsState.stationSettingsDirty) return;
  await loadStationSettings();
  const statusField = "status";
  settingsState[statusField] = "已放弃未保存修改，已恢复为当前已保存配置。";
  showToast("info", "已放弃未保存修改。");
}

export function rebuildBusinessDaysIsOpen() {
  return settingsState.rebuildOpen;
}

export function rebuildBusinessDaysFocusableElements() {
  const dialog = el("rebuild-business-days-dialog");
  if (!dialog) return [];
  return Array.from(dialog.querySelectorAll("button, input, select, textarea, [href]"))
    .filter((node) => !node.disabled && !node.hidden && !node.closest("[hidden]"));
}

export function trapRebuildBusinessDaysFocus(event) {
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

export async function openRebuildBusinessDaysDialog() {
  if (settingsState.stationSettingsDirty) {
    showToast("warning", "请先保存或放弃站点配置，再重新分析已导入订单。");
    return;
  }
  const dialog = el("rebuild-business-days-dialog");
  const backdrop = el("rebuild-business-days-backdrop");
  if (!dialog || !backdrop) return;
  settingsState.rebuildBusinessDaysLastFocus = document.activeElement;
  settingsState.rebuildBusinessDaysCompleted = false;
  const result = el("rebuild-business-days-result");
  settingsState.rebuildResult = "将按当前业务日开始时间重新归属所有已导入订单。";
  settingsState.rebuildOpen = true;
  settingsState.rebuildSource = null;
  settingsState.rebuildReason = '';
  const station = settingsState.stationSettings?.active_station;
  try {
    const source = await fetchJson('/api/settings/order-business-days-source');
    if (!settingsState.rebuildOpen || station !== settingsState.stationSettings?.active_station) return;
    settingsState.rebuildSource = source;
    settingsState.rebuildResult = `已读取 ${source.order_count} 笔订单，当前切点 ${source.boundary}。涉及原业务日：${source.business_dates.join('、') || '无'}。`;
  } catch (error) { settingsState.rebuildResult = `读取来源失败：${friendlyErrorMessage(error)}`; }
  window.setTimeout(() => {
    const cancel = el("rebuild-business-days-cancel");
    if (cancel) cancel.focus();
  }, 0);
}

export function closeRebuildBusinessDaysDialog() {
  if (settingsState.rebuildBusinessDaysBusy) return;
  const dialog = el("rebuild-business-days-dialog");
  const backdrop = el("rebuild-business-days-backdrop");
  settingsState.rebuildOpen = false;
  if (settingsState.rebuildBusinessDaysLastFocus && typeof settingsState.rebuildBusinessDaysLastFocus.focus === "function") settingsState.rebuildBusinessDaysLastFocus.focus();
  settingsState.rebuildBusinessDaysLastFocus = null;
}

export function rebuildBusinessDaysSummary(payload) {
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

export async function rebuildOrderBusinessDays() {
  if (settingsState.rebuildBusinessDaysBusy || !settingsState.rebuildSource) return;
  if (!settingsState.rebuildReason.trim()) { settingsState.rebuildResult = '重新归日必须填写修改原因。'; return; }
  if (settingsState.rebuildSource.station_name !== settingsState.stationSettings?.active_station) {
    settingsState.rebuildResult = '站点已切换，请关闭并重新读取该站订单来源。'; return;
  }
  settingsState.rebuildBusinessDaysBusy = true;
  const confirm = el("rebuild-business-days-confirm");
  const cancel = el("rebuild-business-days-cancel");
  const close = el("rebuild-business-days-close");
  let payload;
  try {
    payload = await fetchJson("/api/settings/rebuild-order-business-days", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true, expected_revision: settingsState.rebuildSource.expected_revision,
        reason: settingsState.rebuildReason.trim() }),
    });
    const message = rebuildBusinessDaysSummary(payload);
    const result = el("rebuild-business-days-result");
    settingsState.rebuildResult = message;
    settingsState.rebuildBusinessDaysCompleted = true;
    settingsState.rebuildBusinessDaysBusy = false;
    closeRebuildBusinessDaysDialog();
    showToast("success", message);
    logOperation("重新分析已导入订单", message);
  } catch (error) {
    settingsState.rebuildBusinessDaysBusy = false;
    const result = el("rebuild-business-days-result");
    settingsState.rebuildResult = `重新分析未完成：${friendlyErrorMessage(error)}`;
    toastError("重新分析未完成：", error);
    return;
  }
  try {
    await loadStationSettings();
    await loadCurrentDashboard();
  } catch (error) {
    const message = "数据已重新分析，页面刷新失败，请手动刷新。";
    const statusField = "status";
    settingsState[statusField] = message;
    showToast("warning", message);
  }
}

export async function loadOperationLogs() {
  const requestEpoch = ++settingsState.operationLogRequestEpoch;
  try {
    const payload = await fetchJson("/api/logs");
    if (requestEpoch !== settingsState.operationLogRequestEpoch) return;
    const logs = operationLogRows(payload);
    PetrolOperationLog.render(logs.map((row, index) => ({
      key: `${row.time || ""}-${index}`,
      title: operationLogTitle(row.action || row.title || "操作"),
      detail: operationLogDetail(row),
    })));
  } catch {
    // local log fallback
  }
}

export function operationLogTitle(action) {
  const titles = {
    history_protection_changed: "历史数据修改保护设置",
    history_protection_backup_failed: "关闭历史保护前备份失败",
    station_settings_saved: "修改站点业务配置",
    station_switched: "切换当前站点",
    station_directory_changed: "调整站点目录",
  };
  return titles[action] || action || "操作";
}

export function auditFieldLabel(path) {
  if (path === "business_day_boundary") return "业务日切点";
  if (path.indexOf("payment_mapping.") === 0) return `支付渠道映射「${path.slice("payment_mapping.".length)}」`;
  if (path.indexOf("density.") === 0) return `油品密度 ${path.slice("density.".length)}`;
  if (path.indexOf("thresholds.") === 0) return `异常阈值 ${path.slice("thresholds.".length)}`;
  if (path.indexOf("gun_map.gun_no.") === 0) return `油枪 ${path.slice("gun_map.gun_no.".length)} 油品`;
  if (path.indexOf("tank_map.") === 0) return `油罐映射 ${path.slice("tank_map.".length)}`;
  return path;
}

export function auditValueText(value) {
  if (value === null || value === undefined) return "（无）";
  if (value === true) return "已配置";
  if (value === false) return "未配置";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

export function operationLogDetail(row) {
  const detail = String(row.detail || row.time || "");
  let data;
  try {
    data = JSON.parse(detail);
  } catch {
    return detail;
  }
  if (!data || typeof data !== "object") return detail;
  if (data.schema === "history-protection-audit/v1") {
    return `本机全部站点：${data.before.enabled ? "开启" : "关闭"} → ${data.after.enabled ? "开启" : "关闭"}；原因：${data.reason}；最近关闭前备份：${data.after.backup_path || "无"}`;
  }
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

Object.assign(settingsActions, { markStationSettingsDirty });
