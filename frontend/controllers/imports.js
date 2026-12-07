import { todayState, loadDashboardDays, loadDashboardDay } from "./today.js";
import { nextTick } from "vue";
import { importsState, importsActions } from "../imports-state.js";
export { importsState };
import { shellState, activeStationName, el, smartImportOwner, smartImportHasPreview, smartImportIsCommitted, smartImportCurrentMode, withButtonLoading, showView, setMessage, logOperation, fetchJson } from "./shell.js";
import { settingsState } from "./settings.js";
import { PetrolSmartImportPreviewList } from "../smart-import-preview-list.js";
import { PetrolSmartImportResults } from "../smart-import-results.js";
import { PetrolStationAPI } from "../api.js";
import { notify as showToast } from "../notifications.js";

// State owned by the imports page/controller, never a process-global store.


export function smartImportIsOpen() {
  return importsState.open;
}

export function smartImportFocusableElements() {
  const dialog = el("smart-import-dialog");
  if (!dialog) return [];
  return Array.from(dialog.querySelectorAll("button, input, select, textarea, [href]"))
    .filter((node) => !node.disabled && !node.hidden && !node.closest("[hidden]"));
}

export function trapSmartImportFocus(event) {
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

export function setSmartImportCommittingState(committing) {
  importsState.committing = committing;
  if (!committing) updateSmartImportConfirmState();
  else nextTick(() => el("smart-import-dialog")?.focus());
}

export function openSmartImportPicker(trigger, mode) {
  const owner = smartImportOwner();
  if (!owner || typeof owner.preparePicker !== "function" || !owner.preparePicker(trigger, mode)) return;
  const picker = el(owner.getMode() === "shift_report" ? "smart-import-shift-files" : "smart-import-order-files");
  if (picker) picker.click();
}

export function setSmartImportDialogOpen(open) {
  importsState.open = open;
  if (open) nextTick(() => (el("smart-import-close") || el("smart-import-dialog"))?.focus());
}

async function releaseSmartImportPreview(previewId) {
  if (previewId) {
    try {
      await PetrolStationAPI.request(`/api/smart-import/previews/${encodeURIComponent(previewId)}`, { method: "DELETE", keepalive: true });
    } catch {
      // 取消清理由服务端的两小时回收兜底；不能阻止用户关闭对话框。
    }
  }
}

export async function cancelSmartImportPreview() {
  const owner = smartImportOwner();
  if (!owner || owner.isCommitting()) return false;
  const discarded = owner.discard();
  if (!discarded) {
    const status = el("smart-import-status");
    importsState.status = "正在保存导入数据，请稍候…";
    return false;
  }
  setSmartImportDialogOpen(false);
  await releaseSmartImportPreview(discarded.previewId);
  if (discarded.lastTrigger && typeof discarded.lastTrigger.focus === "function") discarded.lastTrigger.focus();
  return true;
}

export function selectedSmartImportRows() {
  const owner = smartImportOwner();
  return owner && typeof owner.getSelectedItems === "function" ? owner.getSelectedItems() : [];
}

export function smartImportSelectionMismatchReason() {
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

export function updateSmartImportConfirmState() {
  const rows = selectedSmartImportRows();
  const missingOrderDate = rows.some(row => row.needsBusinessDate && !row.orderBusinessDate);
  const missingRowExclusionConfirmation = rows.some(row => row.requiresRowExclusion && !row.excludeInvalidRowsConfirmed);
  const missingShiftReplacement = rows.some(row=>row.shiftReplacement && (!row.shiftReplacementAcknowledged || !row.shiftReplacementReason?.trim()));
  const replacementIncomplete = importsState.replacement && (importsState.replacementBlocked || !importsState.replacementReason.trim() || !importsState.replacementImpact);
  importsState.mismatchReason = smartImportSelectionMismatchReason();
  const dates = [...new Set(rows.flatMap(row => (row.dates || '').split(',')).filter(Boolean))];
  importsState.confirmLabel = importsState.mismatchReason
    ? (dates.length === 1 ? '导入到 ' + dates[0] : '按各自业务日导入') : '确认导入';
  importsState.validation = missingRowExclusionConfirmation ? "请确认排除已列出的异常订单行。" : (missingOrderDate ? "请选择整张订单表归属的业务日。" : "");
  importsState.confirmDisabled = !rows.length || missingOrderDate || missingRowExclusionConfirmation || missingShiftReplacement || replacementIncomplete;

}

export function duplicateSmartImportRecoveryDates(payload, mode) {
  const files = Array.isArray(payload && payload.files) ? payload.files : [];
  if (!files.length || !files.every((item) => item && item.kind === "duplicate")) return [];
  const expectedKind = mode === "shift_report" ? "shift_report" : "order";
  if (!files.every((item) => (item.original_kind || item.report_type) === expectedKind)) return [];
  const dates = files.reduce((allDates, item) => allDates.concat(item.business_dates || []), []);
  return [...new Set(dates)].sort();
}

export function clearSmartImportResults() {
  PetrolSmartImportResults.clear();
  Object.assign(importsState, { replacement: false, replacementBlocked: false, replacementReason: "", replacementImpact: false, confirmLabel: "确认导入", validation: "", confirmDisabled: true });
}

export function renderSmartImportPreview(payload) {
  const status = el("smart-import-status");
  clearSmartImportResults();
  const mode = smartImportCurrentMode();
  importsState.status = `已识别 ${payload.files.length} 个文件，请确认后导入。系统先按当前业务日边界 ${payload.boundary || "08:00"} 生成候选日期，再将整张订单表归入订单数最多的业务日；不使用文件名。`;
  const kindNames = { order: "订单明细", shift_report: "综合班报", duplicate: "重复文件", unknown: "无法识别" };
  const previewItems = (payload.files || []).map((item) => {
    const effectiveKind = item.kind === "duplicate" ? item.original_kind : item.kind;
    const isCurrentMode = effectiveKind === mode;
    const wrongEntry = !isCurrentMode && (effectiveKind === "order" || effectiveKind === "shift_report");
    return {
      id: item.id, kind: item.kind || "unknown", originalKind: item.original_kind || item.kind || "unknown",
      dates: (item.business_dates || []).join(","), expectedDate: item.expected_business_date || "",
      businessDateMismatch: Boolean(item.business_date_mismatch), filename: item.filename || "未命名文件",
      shiftReplacement:item.shift_replacement || null,shiftReplacementReason:'',shiftReplacementAcknowledged:false,
      expectedReplacementRevision:item.shift_replacement?.expected_revision || null,
      kindLabel: kindNames[item.kind] || "不支持的文件", dateLabel: (item.business_dates || []).join("、") || "未识别业务日",
      messages: item.messages || [], status: item.status || "", hiddenReference: item.kind === "reference",
      checked: Boolean(isCurrentMode && (item.status === "ready" || (item.kind === "order" && (item.status === "needs_business_date" || item.status === "needs_row_exclusion")))),
      disabled: ["skipped", "conflict"].includes(item.status) || !isCurrentMode, requiresRowExclusion: Boolean(isCurrentMode && item.kind === "order" && item.requires_row_exclusion),
      invalidRows: (item.invalid_rows || []).map((issue, index) => ({ key: `${issue.sheet}-${issue.excel_row}-${index}`, text: `${issue.sheet} 第 ${issue.excel_row} 行：${(issue.errors || []).join("；")}` })),
      needsBusinessDate: Boolean(isCurrentMode && item.kind === "order" && item.status === "needs_business_date"),
      dateOptions: (item.business_dates || []).map((date) => ({ value: date, label: !item.business_date_counts || item.business_date_counts[date] == null ? date : `${date}（${item.business_date_counts[date]} 条候选记录）` })),
      needsAttention: Boolean(isCurrentMode && item.kind === "order" && (item.requires_row_exclusion || ["needs_business_date", "conflict"].includes(item.status))),
      wrongEntryMessage: wrongEntry ? (effectiveKind === "order" ? "该文件是订单明细，请使用“上传订单明细”入口。" : "该文件是综合班报，请使用“上传综合班报”入口。") : "",
      initialState: item.status === "conflict" ? "源文件需核对，不可导入" : (item.status === "skipped" || !isCurrentMode ? "将跳过" : (item.requires_row_exclusion ? "待确认排除" : "待导入")),
    };
  });
  PetrolSmartImportPreviewList.render(previewItems);
  updateSmartImportConfirmState();
}

export async function previewSmartImportFiles(files, mode) {
  const list = Array.from(files || []);
  if (!list.length) return;
  const owner = smartImportOwner();
  if (!owner || owner.isCommitting()) return;
  if (owner.hasPreview()) await cancelSmartImportPreview();
  const form = new FormData();
  list.forEach((file) => form.append("files", file));
  // 站点以已保存的配置为准（与请求头 X-Station 同源）；站点下拉在切换获批前只是暂选值，
  // 不能据此写入导入表单，否则守卫未批准时导入会指向未获批的新站点。
  const station = settingsState.stationSettings && settingsState.stationSettings.active_station ? settingsState.stationSettings.active_station : "";
  const session = owner.startPreview(station, mode);
  if (session === null) return;
  if (station) form.append("station", station);
  if (owner.getMode() === "shift_report" && shellState.activeBusinessDate) form.append("expected_business_date", shellState.activeBusinessDate);
  setMessage("loading", "正在上传并识别所选 Excel 文件...");
  const status = el("smart-import-status");
  importsState.status = `正在上传并识别 ${list.length} 个文件，请稍候…`;
  PetrolSmartImportPreviewList.clear();
  setSmartImportDialogOpen(true);
  let payload;
  try {
    payload = await fetchJson("/api/smart-import/preview", { method: "POST", stationName: station, body: form });
  } catch (error) {
    if (!owner.isCurrent(station, session)) return;
    throw error;
  }
  // 上传期间切站或重新选文件：旧响应只由旧会话丢弃，不能打开新站点的预览。
  if (!owner.completePreview(payload, station, session)) {
    await releaseSmartImportPreview(payload?.preview_id);
    return;
  }
  const duplicateDates = duplicateSmartImportRecoveryDates(payload, owner.getMode());
  if (duplicateDates.length) {
    const date = duplicateDates[duplicateDates.length - 1];
    const label = owner.getMode() === "shift_report" ? "综合班报" : "订单明细";
    const message = `${label}均已导入，本次已跳过 ${payload.files.length} 个重复文件；已有业务日：${duplicateDates.join("、")}。`;
    setMessage("info", message);
    showToast("info", message);
    await cancelSmartImportPreview();
    todayState.viewedWorkflowStep = null;
    const refreshed = await refreshSmartImportAfterCommit(duplicateDates);
    if (!refreshed) setMessage("warning", "重复文件已跳过，但页面刷新失败，请手动刷新。");
    return;
  }
  renderSmartImportPreview(payload);
  setSmartImportDialogOpen(true);
}

export function smartImportSelections() {
  const owner = smartImportOwner();
  return owner && typeof owner.getSelections === "function" ? owner.getSelections() : [];
}

export function updateSmartImportPreviewResults(payload) {
  PetrolSmartImportPreviewList.applyResults(payload.files || []);
}

export function renderSmartImportResults(payload) {
  const conflictItems = (payload.files || []).filter((item) => item.status === "conflict");
  const impact = conflictItems.length ? (conflictItems[0].impact || {}) : {};
  const replacementBlocked = conflictItems.some((item) => item.impact && item.impact.replacement_allowed === false);
  const resultModel = {
    items: (payload.files || []).map((item, index) => {
      const message = (item.messages || []).join("；");
      const statusText = item.status === "imported" ? "已导入" : (item.status === "conflict" ? "发现订单冲突，尚未替换" : (item.status === "rolled_back" ? "整批回滚，尚未保存" : "已跳过"));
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
  PetrolSmartImportResults.render(resultModel);
  Object.assign(importsState, { replacement: Boolean(resultModel.conflict), replacementBlocked, replacementReason: "", replacementImpact: false });
  updateSmartImportConfirmState();
}

export function closeSmartImportAfterSuccessfulImport() {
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

export async function refreshSmartImportAfterCommit(successfulDates) {
  try {
    if (successfulDates.length) {
      await loadDashboardDays();
      shellState.activeBusinessDate = successfulDates[successfulDates.length - 1];
      await loadDashboardDay(shellState.activeBusinessDate);
    }

    return true;
  } catch {
    return false;
  }
}

export async function commitSmartImportPreview() {
  const owner = smartImportOwner();
  const commit = owner && typeof owner.startCommit === "function" ? owner.startCommit(activeStationName()) : null;
  if (!commit) return;
  let smartImportCommittedSuccessfully = false;
  setSmartImportCommittingState(true);
  const button = el("smart-import-confirm");
  try {
    const payload = await fetchJson("/api/smart-import/commit", {
      method: "POST",
      stationName: commit.station,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preview_id: commit.preview.preview_id,
        selections: smartImportSelections(),
        confirm_date_mismatch: Boolean(importsState.mismatchReason),
        confirm_expected_date_mismatch: Boolean(importsState.mismatchReason),
        replace_order_conflicts: importsState.replacement && !importsState.replacementBlocked,
        confirm_replacement_impact: importsState.replacementImpact,
        replacement_reason: importsState.replacementReason.trim(),
      }),
    });
    // 提交期间不会允许切站；仍复核会话以防其他入口替换了预览上下文。
    if (!owner.isCurrent(commit.station, commit.token)) return;
    updateSmartImportPreviewResults(payload);
    renderSmartImportResults(payload);
    owner.markCommitted(payload.replacement_required);
    todayState.viewedWorkflowStep = null;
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
  } catch (error) {
    const detail = error && error.detail;
    if (detail?.code === 'operation_cancelled') {
      importsState.status = '已取消导入，文件选择已保留。';
      return;
    }
    if (detail && detail.code === "batch_import_rolled_back" && detail.replacement_required && owner.isCurrent(commit.station, commit.token)) {
      const reasonDraft = importsState.replacementReason;
      updateSmartImportPreviewResults(detail);
      renderSmartImportResults(detail);
      importsState.replacementReason = reasonDraft;
      owner.markCommitted(true);
      const message = "整批导入已回滚。请核对冲突影响、填写原因后再次确认。";
      setMessage("warning", message);
      showToast("warning", message);
      updateSmartImportConfirmState();
      return;
    }
    throw error;
  } finally {
    owner.finishCommit(commit.token);
    setSmartImportCommittingState(false);
    if (smartImportCommittedSuccessfully && owner.isCurrent(commit.station, commit.token)) closeSmartImportAfterSuccessfulImport();
  }
}

export async function uploadOrderFile(file) { return previewSmartImportFiles(file ? [file] : [], "order"); }

export async function uploadShiftReportFiles(files) { return previewSmartImportFiles(files, "shift_report"); }

Object.assign(importsActions, { updateSmartImportConfirmState });
