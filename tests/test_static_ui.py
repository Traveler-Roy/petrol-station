import re
from pathlib import Path


STATIC = Path(__file__).resolve().parents[1] / "src" / "petrol_station_app" / "static"


def test_shift_view_is_now_the_shift_report_review_panel():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "班报核对" in html
    assert "交接班录入" not in html
    assert 'id="workflow-shift-detail"' in html
    assert 'data-view="shift"' not in html
    assert 'id="shift-report-panel"' in html
    assert "shift-workbench" not in html

    for text in [
        "renderShiftReportPanel",
        "待上传综合班报表",
        "确认班报",
        "逐枪泵码表",
        "双口径",
        "missed-row",
        "shift-reconciliation-list",
        "分油品统计",
        "回罐未补录，净销量=毛走字",
        "confirm-shift-report",
        "renderShiftGunTable",
        "renderShiftOilTable",
    ]:
        assert text in js


def test_shift_panel_keeps_return_oil_supplement_and_collapsible_tank_entry():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        'id="return-oil-92"',
        'id="return-oil-95"',
        'id="return-oil-0"',
        'id="shift-cash-actual"',
        'id="shift-handover-person"',
        'id="save-return-oil-supplement"',
        "保存补录",
        "/supplements/return_oil",
        "function saveReturnOilSupplement",
        "tank-supplement",
        'id="save-tank-entry"',
        "油罐手工补录",
    ]:
        assert text in js


def test_today_workflow_has_separate_order_and_shift_smart_import_entries():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    topbar = html.split('<header class="topbar">')[1].split("</header>")[0]
    assert "上传订单明细" not in topbar
    assert "上传综合班报" not in topbar
    assert "导入营业数据" not in topbar
    assert 'id="smart-import-order-files"' in html
    assert 'id="smart-import-shift-files"' in html

    for text in [
        "function uploadShiftReportFiles",
        'openSmartImportPicker(el("workflow-order-upload"), "order")',
        'openSmartImportPicker(el("workflow-shift-upload"), "shift_report")',
        "/api/smart-import/preview",
        'form.append("station", station)',
    ]:
        assert text in js


def test_today_workflow_has_independent_import_and_optional_shift_actions():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="top-new-business-day"' in html
    assert "导入新业务日" in html
    assert "上传班报（可选）" in js
    assert "workflow-skip-shift-report" in js
    assert "function skipShiftReport" in js
    assert "completed-upload-shift-report" in js


def test_smart_import_uses_separate_safe_order_and_shift_entry_points():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    # The daily workflow has two multi-file pickers; reference files are not
    # exposed to ordinary customers.
    assert 'id="smart-import-order-files"' in html
    assert 'id="smart-import-shift-files"' in html
    assert 'id="smart-import-files"' not in html
    assert 'id="smart-import-dialog"' in html
    assert 'id="first-use-import-card"' in html
    assert 'multiple' in html.split('id="smart-import-order-files"')[1].split(">", 1)[0]
    assert 'multiple' in html.split('id="smart-import-shift-files"')[1].split(">", 1)[0]
    assert "/api/smart-import/preview" in js
    assert "/api/smart-import/commit" in js
    assert "/api/smart-import/previews/" in js
    assert "function openSmartImportPicker" in js
    assert "function renderSmartImportPreview" in js
    assert "function commitSmartImportPreview" in js
    assert "function cancelSmartImportPreview" in js
    assert "function renderFirstUseImportCard" in js
    assert "event.target.files?.[0]" not in js
    assert "客户历史对照表" not in html
    assert "选择客户历史表" not in html

    # Preview content from files is rendered as text, never interpolated HTML.
    preview_js = js.split("function renderSmartImportPreview", 1)[1].split("function ", 1)[0]
    assert ".textContent" in preview_js
    assert ".innerHTML" not in preview_js

    for selector in [
        ".first-use-import-card",
        ".smart-import-backdrop",
        ".smart-import-dialog",
        ".smart-import-file-row",
        ".smart-import-dialog:focus",
        "prefers-reduced-motion",
    ]:
        assert selector in css


def test_smart_import_commit_only_loads_dashboard_when_an_imported_day_exists():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    commit_js = js.split("function commitSmartImportPreview", 1)[1].split("function ", 1)[0]
    assert "payload.order_business_dates" in commit_js
    refresh_js = js.split("async function refreshSmartImportAfterCommit", 1)[1].split("async function commitSmartImportPreview", 1)[0]
    assert "if (successfulDates.length)" in refresh_js
    assert "waiting_for_order" in commit_js
    assert "confirm_date_mismatch" in commit_js
    assert "updateSmartImportPreviewResults(payload)" in commit_js
    assert "closeSmartImportAfterSuccessfulImport" in commit_js


def test_successful_smart_import_closes_preview_even_when_refresh_fails():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    commit_js = js.split("async function commitSmartImportPreview", 1)[1].split("// 保留旧函数名", 1)[0]
    assert "let smartImportCommittedSuccessfully = false;" in commit_js
    assert "smartImportCommittedSuccessfully = Number(payload.imported_count || 0) > 0;" in commit_js
    assert "if (smartImportCommittedSuccessfully) closeSmartImportAfterSuccessfulImport();" in commit_js
    assert "smartImportOrderCommitted" not in commit_js
    assert "const refreshed = await refreshSmartImportAfterCommit(payload.business_dates || orderDates);" in commit_js
    assert '"数据已导入，页面刷新失败，请手动刷新。"' in commit_js
    assert "const message = refreshed ? completedMessage" in commit_js
    assert "finally" in commit_js
    close_js = js.split("function closeSmartImportAfterSuccessfulImport", 1)[1].split("async function refreshSmartImportAfterCommit", 1)[0]
    assert "smartImportCommitting" not in close_js
    assert "#workflow-current-task button.primary-button" in close_js


def test_smart_import_refresh_selects_latest_imported_day():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    refresh_js = js.split("async function refreshSmartImportAfterCommit", 1)[1].split("async function commitSmartImportPreview", 1)[0]
    assert "successfulDates[successfulDates.length - 1]" in refresh_js


def test_today_dashboard_explicitly_skips_legacy_analytics_payload():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    load_day = js.split("async function loadDashboardDay(value)", 1)[1].split("function ", 1)[0]
    assert "?include_analytics=false" in load_day


def test_smart_import_hides_wrong_kind_and_mismatch_for_single_type_preview():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    update_js = js.split("function updateSmartImportConfirmState", 1)[1].split("function ", 1)[0]
    render_js = js.split("function renderSmartImportPreview", 1)[1].split("async function previewSmartImportFiles", 1)[0]
    assert "const isCurrentMode = item.kind === smartImportMode" in render_js
    assert "请使用“上传订单明细”入口" in render_js
    assert "请使用“上传综合班报”入口" in render_js
    assert "smartImportSelectionHasMismatch" in update_js
    assert "confirm.disabled" in update_js


def test_smart_import_preview_and_results_explain_boundary_and_replace_pending_states():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    render_js = js.split("function renderSmartImportPreview", 1)[1].split("async function previewSmartImportFiles", 1)[0]
    result_js = js.split("function updateSmartImportPreviewResults", 1)[1].split("function renderSmartImportResults", 1)[0]
    assert "payload.boundary" in render_js
    assert "业务日边界" in render_js
    assert "已导入" in result_js
    assert "已跳过" in result_js


def test_business_day_boundary_setting_explains_0800_range_and_history_protection():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "08:00 至次日 08:00" in html
    assert "仅影响此后新导入订单的业务日归属" in html
    assert "已保存业务日和历史报表不变" in html
    assert "已保存业务日和历史报表不变" in js


def test_smart_import_additions_avoid_optional_chaining_and_flatmap_for_firefox_115():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    smart_import_functions = js.split("function appendSmartImportText", 1)[1].split("async function loadDashboardDays", 1)[0]
    smart_import_bindings = js.split('el("smart-import-order-files")', 1)[1].split('el("business-day-select")', 1)[0]
    assert "?." not in smart_import_functions
    assert "flatMap(" not in smart_import_functions
    assert "?." not in smart_import_bindings
    assert "flatMap(" not in smart_import_bindings


def test_smart_import_prevents_cancel_cleanup_while_commit_is_in_flight():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "let smartImportCommitting = false;" in js
    cancel_js = js.split("async function cancelSmartImportPreview", 1)[1].split("function ", 1)[0]
    commit_js = js.split("async function commitSmartImportPreview", 1)[1].split("async function uploadOrderFile", 1)[0]
    assert "if (smartImportCommitting)" in cancel_js
    assert "smartImportCommitting = true;" in commit_js
    assert "smartImportCommitting = false;" in commit_js
    assert "setSmartImportCommittingState(true)" in commit_js
    assert "setSmartImportCommittingState(false)" in commit_js
    assert "!smartImportCommitting" in js.split('window.addEventListener("pagehide"', 1)[1]


def test_smart_import_custom_modal_traps_tab_and_restores_trigger_focus():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "function smartImportFocusableElements",
        "function trapSmartImportFocus",
        "event.key !== \"Tab\"",
        "event.shiftKey",
        "smartImportLastTrigger.focus()",
        'el("smart-import-close")',
    ]:
        assert text in js


def test_imports_list_marks_batch_kind_for_orders_and_shift_reports():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for text in [
        'batch.kind === "shift_report"',
        "kind-badge",
        "班次日期",
        "gun_count",
        "班报",
        "订单",
        "确定删除班报导入",
    ]:
        assert text in js

    assert ".kind-badge" in css
    assert ".kind-badge.shift-report" in css


def test_shift_report_deletion_warns_about_stale_reports_without_claiming_excel_deletion():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "若有旧报表，将标记为失效",
        "必须重新上传班报，或明确跳过班报后重新生成报表",
        "reports_invalidated",
        "业务日已回到待上传班报状态",
        "已删除来源记录",
    ]:
        assert text in js

    assert "已删除来源文件" not in js
    assert "错误来源文件已删除" not in js


def test_old_per_gun_handover_workbench_is_removed():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "renderShiftShell",
        "submitBatchHandover",
        "submitTakeoverReview",
        "returnHandoverForCorrection",
        "selectedHandoverGuns",
        "renderTakeoverReview",
        "接班字码",
        "交班字码",
        "shiftSessionMeta",
        "showShiftMode",
    ]:
        assert text not in js
    assert "交接班录入" not in html


def test_dashboard_shell_matches_approved_concept_structure():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "今日工作",
        "历史业务日",
        "本地数据 · 正常",
        "完成今天的工作",
        "支付方式占比",
        "经营分析",
        "数据可信度",
        "下载全部",
    ]:
        assert text in html

    for css_class in [
        ".donut-chart",
        ".view-panel",
        ".primary-button",
    ]:
        assert css_class in css

    assert "renderCompletedDonut" in js
    assert "renderAlerts" in js


def test_topbar_responsive_layout_and_real_station_name():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert "盈曦建北加油站" in html
    assert "幸福加油站" not in html
    assert "flex-wrap: wrap" in css
    assert "grid-template-rows: auto 1fr auto" in css
    assert "flex: 1 1 430px" in css


def test_sidebar_navigation_matches_customer_goal_architecture():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    nav = html.split('<nav class="side-nav"')[1].split("</nav>")[0]
    nav_targets = re.findall(r'data-target-view="([^"]+)"', nav)
    assert nav_targets == ["today", "history", "analytics"]
    assert "班报核对" not in nav
    assert "数据中心" not in nav
    assert 'data-target-view="settings"' in html
    assert 'data-target-view="help"' in html
    assert 'data-view="today"' in html
    assert 'data-view="history"' in html
    assert 'data-view="analytics"' in html
    assert 'data-view="settings"' in html
    assert 'data-view="help"' in html
    assert 'const subViewParents = {' not in js


def test_global_header_does_not_compete_with_daily_workflow():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    topbar = html.split('<header class="topbar">')[1].split("</header>")[0]

    assert "上传订单明细" not in topbar
    assert "上传综合班报" not in topbar
    assert "生成并下载报表" not in topbar
    assert 'id="business-day-select"' in topbar
    assert 'id="station-select"' in topbar
    assert "本地数据" in topbar
    assert 'id="system-time"' not in topbar


def test_health_check_preserves_customer_facing_local_data_status():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    health = js.split("async function checkHealth", 1)[1].split("function ", 1)[0]
    assert '"本地数据 · 正常"' in health
    assert '"本地数据 · 未连接"' in health
    assert "本地系统运行正常" not in health


def test_today_view_contains_one_five_step_workflow_and_one_primary_task():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    today = html.split('data-view="today"')[1].split('<section class="view-panel"', 1)[0]

    for step in ["上传订单", "上传班报", "核对差异", "确认班报", "生成报表"]:
        assert step in today
    assert today.count('data-workflow-step="') == 5
    assert 'id="workflow-current-task"' in today
    assert 'id="workflow-context"' in today
    assert "function renderTodayWorkspace" in js
    assert "PetrolWorkflow.derive" in js
    assert "workflow-acknowledge-difference" in js


def test_completed_dashboard_prioritizes_reports_and_visual_results():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        'id="completed-dashboard"',
        'id="completed-report-band"',
        'id="completed-download-all"',
        'id="completed-kpi-strip"',
        'id="completed-oil-chart"',
        'id="completed-payment-chart"',
        'id="completed-trend-chart"',
        "返回今日任务进行修正",
    ]:
        assert text in html
    assert "function renderCompletedDashboard" in js
    assert "function renderCompletedReportBand" in js
    assert "function downloadCompletedReportBatch" in js


def test_history_is_organized_by_business_day_not_backend_modules():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    history = html.split('data-view="history"')[1].split('<section class="view-panel"', 1)[0]
    assert 'id="business-day-history-list"' in history
    assert 'id="history-day-detail"' in history
    for label in ["经营结果", "报表下载", "数据来源", "待处理事项", "修正与补充数据"]:
        assert label in history
    assert "数据中心" not in html
    assert "function loadBusinessDayHistory" in js
    assert "function renderBusinessDayHistory" in js
    assert "function openHistoricalBusinessDay" in js


def test_settings_groups_risk_and_keeps_dirty_actions_visible():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    settings = html.split('data-view="settings"')[1].split('<section class="view-panel"', 1)[0]

    for text in [
        "站点管理",
        "业务日与核对规则",
        "油枪、油罐和支付映射",
        "本地数据与备份",
        "操作日志",
        'id="settings-save-bar"',
        "有未保存修改",
        "放弃修改",
        "保存更改",
    ]:
        assert text in settings
    assert settings.index("保存更改") < settings.index("重新分析已导入订单")


def test_help_view_teaches_the_five_step_workday():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    help_view = html.split('data-view="help"')[1]
    for text in ["上传订单", "上传班报", "核对差异", "确认结果", "生成报表", "业务日"]:
        assert text in help_view


def test_redesign_css_matches_accepted_tokens_and_responsive_contract():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for text in [
        "--brand-deep: #004b36",
        "--primary: #0a7d3a",
        "--page-bg: #f4f6f5",
        "--surface: #ffffff",
        "--ink: #101614",
        "--muted-ink: #56635e",
        ".workflow-steps",
        ".workflow-current-task",
        ".report-download-band",
        ".kpi-strip",
        ".business-day-list",
        ".settings-save-bar",
        "@media (max-width: 1180px)",
        "@media (max-width: 900px)",
        "@media (prefers-reduced-motion: reduce)",
    ]:
        assert text in css
    assert "backdrop-filter:" not in css
    assert "background-clip: text" not in css


def test_core_redesign_controls_have_accessible_names_and_live_status():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'aria-label="今日工作进度"' in html
    assert 'aria-live="polite"' in html
    assert 'aria-label="报表下载"' in html
    assert 'aria-label="主导航"' in html
    assert 'aria-label="关闭明细"' in html


def test_completed_mode_hides_workflow_chrome_without_layout_residue():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="today-header"' in html
    assert "[hidden]" in css
    assert "display: none !important" in css
    assert 'el("today-header").hidden = state.mode === "dashboard"' in js


def test_workflow_names_shift_confirmation_explicitly():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "<strong>确认班报</strong>" in html
    assert '"确认班报与订单核对结果"' in js
    assert '"确认班报核对结果"' in js
    assert '"确认后，该业务日将标记为已确认，随后即可生成正式报表。"' in js


def test_completed_dashboard_shows_shift_confirmation_status():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'id="completed-confirmation-status"' in html
    assert "班报核对已确认" in js
    assert ".completed-confirmation-status" in css


def test_900px_navigation_shows_all_destinations_without_scroll_trap():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    responsive = css.rsplit("@media (max-width: 900px)", 1)[1]
    assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in responsive
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in responsive
    assert "overflow: visible" in responsive
    assert "width: auto" in responsive


def test_completed_chart_cards_use_compact_desktop_geometry():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    layout = css.split(".completed-chart-layout {", 1)[1].split("}", 1)[0]
    assert "align-items: start" in layout
    assert ".completed-chart-body" in css
    assert "grid-template-columns: minmax(148px, 0.75fr) minmax(0, 1.25fr)" in css
    assert "min-height: 190px" not in css.split(".completed-chart-layout", 1)[1].split("#completed-trend-chart", 1)[0]
    assert 'body.className = "completed-chart-body"' in js
    assert "target.replaceChildren(heading, body);" in js


def test_completed_rankings_show_a_compact_top_three_and_a_full_detail_action():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "function renderLegend(targetId, rows, valueKey, maxRows = 8)" in js
    assert "const visibleRows = rows.slice(0, maxRows);" in js
    assert "renderLegend(legendId, rows, valueKey, 3)" in js
    assert 'data-chart-detail="${type}"' in js
    assert "查看全部" in js


def test_completed_rankings_do_not_have_an_internal_scrollbar():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    block = css.split(".completed-chart-body .rank-list", 1)[1].split("}", 1)[0]
    assert "overflow-y" not in block
    assert "max-height" not in block


def test_history_view_links_five_business_day_sections():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    history = html.split('data-view="history"')[1].split('<section class="view-panel"')[0]
    for target in ["results", "reports", "sources", "attention", "corrections"]:
        assert f'data-history-section="{target}"' in history
    assert 'id="history-back"' in history
    assert "function renderHistorySection" in js
    assert "function openHistoricalBusinessDay" in js
    assert "subViewParents" not in js


def test_settings_view_includes_operation_log_section():
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    settings_panel = html.split('data-view="settings"')[1]
    assert 'id="operation-log"' in settings_panel
    assert "操作日志" in settings_panel
    assert 'data-view="logs"' not in html


def test_report_management_keeps_manual_non_oil_supplement_as_a_secondary_workflow():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="save-non-oil-supplement"' in html
    assert 'id="supplement-business-date"' in html
    assert "function saveNonOilSupplement" in js
    assert "/supplements/non_oil" in js


def test_today_switches_from_workflow_to_completed_visual_results():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="workflow-steps"' in html
    assert 'id="completed-dashboard"' in html
    assert "business-day-select" in html
    assert 'data-view="analytics"' in html
    assert 'data-target-view="analytics"' in html
    assert "analytics-quality-bar" in html
    assert "workflow-generate-reports" in js
    assert "top-report-links" not in html
    assert "top-report-folder" not in html
    assert "尚未生成报表" not in html
    assert "hidden-file-input" in html
    assert 'id="generate-reports"' not in html
    assert 'id="report-links"' not in html
    assert "报表下载" in html
    assert "chart-detail-drawer" in html
    assert "chart-detail-backdrop" in html
    assert 'data-chart-detail="oil"' in html
    assert 'data-chart-detail="payment"' in html
    assert html.index('id="workflow-steps"') < html.index('id="completed-dashboard"')
    assert "workflow-order-upload" in js
    assert "workflow-shift-upload" in js
    assert 'class="metric-icon' not in html
    assert html.index('data-view="today"') < html.index('data-view="analytics"')

    assert ".chart-stack" in css
    assert "grid-template-columns: minmax(0, 1fr)" in css
    assert ".chart-panel.featured" in css
    assert ".chart-detail-drawer" in css
    assert ".chart-detail-backdrop" in css
    assert ".donut-segment.active" in css
    assert "transform: scale(1.035)" not in css
    assert ".donut-chart.has-data" in css
    assert "background: transparent" in css
    assert "width: 280px" in css
    assert "min-height: 430px" not in css

    assert "function showChartDetail" in js
    assert "function closeChartDetail" in js
    assert "loadCurrentDashboard" in js
    assert "loadDashboardDays" in js
    assert "loadAnalyticsView" in js
    assert "triggerReportDownloads" in js
    assert "renderTopReportLinks" not in js
    assert "/api/business-days" in js
    assert "/api/business-days/" in js
    assert "renderChartDetail" in js
    assert "renderDonutSvg" in js
    assert 'fill="${palette[index % palette.length]}"' in js
    assert 'stroke="${palette[index % palette.length]}"' in js
    assert 'target.classList.toggle("has-data", Boolean(paths))' in js
    assert '--legend-color:${palette[index % palette.length]}' in js
    assert "activeSegment" in js
    assert "SEGMENT_OVERLAP_DEGREES" in js
    assert "activeSegment = { type: null, index: null }" in js
    assert "data-chart-detail" in js
    assert "top-order-upload-trigger" in js
    assert "top-shift-upload-trigger" in js
    assert "chart-detail-backdrop" in js
    assert "/api/smart-import/preview" in js
    assert "/api/business-days" in js
    assert "/api/upload/orders" not in js


def test_shift_draft_autosaves_tank_rows_to_the_server():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "function scheduleShiftDraftSave",
        "function persistShiftDraft",
        "/draft`, {",
        "scheduleShiftDraftSave();",
        "tank_rows: tankRows",
    ]:
        assert text in js


def test_settings_view_exposes_persisted_station_configuration():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "business-day-boundary",
        "density-92",
        "tank-difference-threshold",
        "settings-gun-map",
        "settings-tank-map",
        "save-station-settings",
    ]:
        assert text in html
    for text in [
        "function loadStationSettings",
        "function saveStationSettings",
        "/api/settings/station",
        "stationSettings.gun_map",
        "stationSettings.tank_map",
    ]:
        assert text in js


def test_settings_view_has_explicit_dirty_actions_and_guarded_order_reanalysis():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        'id="station-settings-dirty"',
        'id="save-station-settings"',
        'id="discard-station-settings"',
        "保存更改",
        "放弃修改",
        'id="rebuild-order-business-days"',
        'id="rebuild-business-days-dialog"',
        'id="rebuild-business-days-confirm"',
        'id="rebuild-business-days-cancel"',
        "只会重新按订单支付时间归属业务日",
        "班报、手工补录、参考数据和已生成报表不会移动",
    ]:
        assert text in html

    for text in [
        "function setStationSettingsDirty",
        "function discardStationSettings",
        "function openRebuildBusinessDaysDialog",
        "function closeRebuildBusinessDaysDialog",
        "function rebuildOrderBusinessDays",
        "/api/settings/rebuild-order-business-days",
        "event.key === \"Escape\"",
    ]:
        assert text in js


def test_settings_and_reanalysis_paths_avoid_modern_optional_syntax_for_firefox_115():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    def function_block(name):
        start = js.index(f"function {name}")
        end = js.find("\nfunction ", start + 1)
        return js[start:] if end == -1 else js[start:end]

    for name in [
        "renderStationSettings",
        "parsePaymentMapping",
        "saveStationSettings",
        "switchActiveStation",
        "discardStationSettings",
        "openRebuildBusinessDaysDialog",
        "closeRebuildBusinessDaysDialog",
        "rebuildBusinessDaysSummary",
        "rebuildOrderBusinessDays",
    ]:
        block = function_block(name)
        assert "?." not in block
        assert "??" not in block
        assert ".flatMap(" not in block


def test_reanalysis_success_is_not_relabelled_as_failure_when_refresh_fails():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    start = js.index("async function rebuildOrderBusinessDays")
    end = js.find("\nfunction ", start + 1)
    block = js[start:] if end == -1 else js[start:end]

    assert "payload = await fetchJson(\"/api/settings/rebuild-order-business-days\"" in block
    assert "数据已重新分析，页面刷新失败，请手动刷新。" in block
    assert block.index("closeRebuildBusinessDaysDialog();") < block.index("await loadStationSettings();")


def test_station_switch_is_guarded_while_settings_are_dirty_or_saving():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    start = js.index("async function switchActiveStation")
    end = js.find("\nfunction ", start + 1)
    block = js[start:] if end == -1 else js[start:end]

    for text in [
        "stationSettingsDirty",
        "stationSettingsSaving",
        "请先保存或放弃站点配置，再切换站点。",
        "站点配置保存中，请等待完成后再切换站点。",
        "select.value = previous",
    ]:
        assert text in block


def test_history_sources_keep_upload_batch_delete_warnings():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "数据来源" in html
    assert 'data-view="imports"' not in html
    assert 'id="imports-list"' in html
    assert 'id="imports-result"' in html

    for text in [
        "function loadImportBatches",
        "function renderImportBatches",
        "function deleteImportBatch",
        "/api/imports",
        "data-delete-import",
        "day_flags",
        "window.confirm",
        "删除订单后需重新生成报表",
        "function deleteHistoricalSourceBatch",
    ]:
        assert text in js


def test_history_sources_render_shift_report_rows_and_reuse_batch_deletion():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    sources_block = js.split('if (section === "sources")', 1)[1].split('if (section === "attention")', 1)[0]
    for text in [
        'source.kind === "shift_report"',
        "kind-badge",
        "综合班报",
        "gun_count",
        "historyDeleteSource",
    ]:
        assert text in sources_block

    delete_block = js.split("async function deleteHistoricalSourceBatch", 1)[1].split("function renderSourceBatches", 1)[0]
    for text in [
        "confirmBatchDeletion(batch)",
        'payload.kind === "shift_report"',
        "shiftReportDeletionStatus(payload)",
    ]:
        assert text in delete_block


def test_analytics_v2_view_has_ordered_sections_and_no_v1_wording():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    analytics_panel = html.split('data-view="analytics"')[1].split('<section class="view-panel"', 1)[0]

    # 信息架构按基线顺序：数据可信度→摘要→对比→透明结论→五类客户卡→名单→抽屉→临时观察
    ordered_ids = [
        "analytics-quality-bar",
        "analytics-summary-grid",
        "analytics-comparison",
        "analytics-insights",
        "analytics-segment-cards",
        "analytics-customer-list",
        "analytics-customer-drawer",
        "analytics-temporary",
    ]
    positions = [analytics_panel.index(f'id="{section_id}"') for section_id in ordered_ids]
    assert positions == sorted(positions)

    for text in [
        "数据可信度",
        "近期经营摘要",
        "最近 7 个业务日 vs 此前 7 个业务日",
        "变化结论与依据",
        "客户经营",
        "客户名单",
        "临时观察",
        'id="analytics-search"',
        'id="analytics-segment-filter"',
        'id="analytics-sort-by"',
        'id="analytics-sort-order"',
        'id="analytics-prev-page"',
        'id="analytics-next-page"',
        'id="analytics-page-info"',
    ]:
        assert text in analytics_panel

    # V1 措辞与结构必须消失：销量预测主角、RFM、高价值会员、旧 Tab、member-row 网格
    for text in [
        "销量预测",
        "销量趋势与 7 日预测",
        "RFM",
        "高价值会员",
        "会员分析",
        "analytics-tab",
        "data-analytics-section",
        "forecast-card",
        "forecast-chart",
        "rfm-segments",
        "member-row",
        "member-list",
        "analytics-kpi-grid",
        "high-value-members",
    ]:
        assert text not in analytics_panel

    for text in [
        "setAnalyticsTab",
        "renderForecastChart",
        "renderForecastBarChart",
        "setAnalyticsKpi",
        "renderAnalytics(analytics",
        "member-detail",
        "rfm-status",
        "高价值会员",
        "RFM 分层",
    ]:
        assert text not in js


def test_analytics_v2_loads_on_demand_with_stale_response_guards():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    # 按需加载：进入经营分析视图才请求分析接口
    assert 'if (targetView === "analytics") loadAnalyticsView();' in js
    assert 'fetchJson(`/api/analytics/overview' in js
    assert 'fetchJson(`/api/analytics/customers?' in js

    # 今日工作链路不拉取经营分析 V2 接口
    load_day = js.split("async function loadDashboardDay(value)", 1)[1].split("function ", 1)[0]
    assert "?include_analytics=false" in load_day
    assert "/api/analytics" not in load_day

    # request token + AbortController 丢弃过期响应
    for text in [
        "AbortController",
        "PetrolAnalyticsUI.beginRequest(analyticsV2,",
        "PetrolAnalyticsUI.isCurrentRequest(analyticsV2,",
        "analyticsControllers[scope].abort()",
        'error.name === "AbortError"',
    ]:
        assert text in js

    # 快速切换业务日：分析页打开时按新截止业务日重载
    assert "if (analyticsViewIsActive()) loadAnalyticsView();" in js

    # 站点切换清空列表/详情/PIN 授权/手机号原值
    station_block = js.split("async function switchActiveStation", 1)[1].split("function ", 1)[0]
    assert "resetAnalyticsForStationSwitch();" in station_block
    reset_block = js.split("function resetAnalyticsForStationSwitch", 1)[1].split("function ", 1)[0]
    for text in [
        "analyticsAbortAll()",
        '"/api/security/pin/authorization"',
        "PetrolAnalyticsUI.applyStationSwitch(analyticsV2)",
        "closeAnalyticsPinDialog()",
        "closeAnalyticsCustomerDrawer()",
    ]:
        assert text in reset_block


def test_analytics_v2_customer_data_is_rendered_via_dom_text_not_html():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    # 经营分析 V2 区块内客户相关文本一律 DOM 构建，禁止 innerHTML 拼接注入面
    block = js.split("经营分析 V2：按需加载", 1)[1].split("async function generateReports", 1)[0]
    assert "innerHTML" not in block
    assert ".textContent" in block
    assert "document.createElement" in block


def test_analytics_v2_drawer_has_escape_focus_trap_and_focus_restore():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    drawer = html.split('id="analytics-customer-drawer"')[1].split("</aside>")[0]
    assert 'role="dialog"' in drawer or 'role="dialog"' in html.split('id="analytics-customer-drawer"')[0].rsplit("<aside", 1)[1]
    assert 'aria-modal="true"' in html
    assert 'id="analytics-drawer-close"' in html

    for text in [
        "analyticsCustomerTrigger = document.activeElement",
        "analyticsCustomerTrigger.focus()",
        "function trapAnalyticsDrawerFocus",
        "function analyticsDrawerIsOpen",
        "closeAnalyticsCustomerDrawer();",
        'event.key === "Escape"',
        "PetrolAnalyticsUI.nextFocusIndex",
    ]:
        assert text in js


def test_analytics_v2_pin_flow_protects_phone_and_never_persists_secrets():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    module = (STATIC / "analytics-ui.js").read_text(encoding="utf-8")

    for text in [
        'id="analytics-pin-dialog"',
        'id="analytics-pin-input"',
        'id="analytics-pin-confirm"',
        'id="analytics-pin-submit"',
        "站长 PIN 验证",
    ]:
        assert text in html

    for text in [
        "/api/security/pin/status",
        "/api/security/pin/setup",
        "/api/security/pin/verify",
        "/phone/reveal",
        "Authorization: `Bearer ${analyticsV2.pinToken}`",
        "首次设置站长 PIN",
        "查看完整手机号",
        "已保护",
        "PetrolAnalyticsUI.clearPinAuthorization",
        "PetrolAnalyticsUI.applyPinAuthorization",
        "scheduleAnalyticsPinExpiry",
    ]:
        assert text in js

    # 手机号原值不落任何持久层与隐藏 DOM
    assert "localStorage" not in js
    assert "sessionStorage" not in js
    assert "maskPhoneDisplay" in module

    # 关闭详情即清手机号原值
    close_block = js.split("function closeAnalyticsCustomerDrawer", 1)[1].split("function ", 1)[0]
    assert 'analyticsV2.revealedPhone = "";' in close_block


def test_analytics_v2_unavailable_segment_renders_disabled_card_with_reason():
    module = (STATIC / "analytics-ui.js").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    # 流失关注等 available=false 的分类：禁用卡 + 原因，不可点击、不出名单
    assert "segmentCardsModel" in module
    assert "available = info.available !== false" in module
    assert "analytics-segment-card disabled" in js
    assert 'aria-disabled' in js
    assert ".analytics-segment-card.disabled" in css


def test_static_ui_has_report_history_and_log_rendering():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "report-history",
        "operation-log",
    ]:
        assert text in html

    for text in [
        "loadReportHistory",
        "renderReportHistory",
        "/api/reports/history",
        "loadOperationLogs",
        "/api/logs",
    ]:
        assert text in js


def test_shift_report_panel_has_single_active_function_set():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for name in [
        "renderShiftReportPanel",
        "renderShiftGunTable",
        "renderShiftOilTable",
        "confirmShiftReport",
        "saveReturnOilSupplement",
        "uploadShiftReportFiles",
        "saveTankEntry",
        "renderTankEntryRows",
    ]:
        assert js.count(f"function {name}") == 1


def test_dashboard_has_a_reconciliation_card_for_auditable_differences():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="reconciliation-list"' in html
    assert "renderReconciliation" in js


def test_report_management_keeps_manual_supplement_but_hides_customer_reference_upload():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="import-references"' not in html
    assert "选择客户历史表" not in html
    assert 'aria-label="修正与补充数据"' in html


def test_daily_customer_ui_has_no_customer_history_three_table_copy():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "客户历史表仅作只读基准" not in html
    assert "导入客户历史三表后展示差异来源" not in js
    assert "订单明细、综合班报与手工补录" in html
    assert "订单明细、综合班报和手工补录" in js


def test_customer_ui_only_exposes_formal_report_generation():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "生成预览版" not in html
    assert 'id="report-mode"' not in html
    assert 'const mode = "formal"' in js


def test_chart_detail_open_and_close_toggle_the_drawer_and_backdrop():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'classList.add("open")' in js
    assert 'classList.remove("open")' in js
    assert 'activeSegment = { type: null, index: null }' in js


def test_chart_detail_drawer_keeps_the_selected_summary_and_all_segments_visible():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    # 选中时顶部显示摘要，但下方仍始终给出完整列表，避免看起来像缺失数据。
    for text in [
        "activeSegment.type === type && activeSegment.index != null",
        "`当前选中：${selected.name}`",
        "renderSelectedDetail",
        "renderDetailMetricRow",
        "单 · ${percent}%",
    ]:
        assert text in js
    assert "const shown = selected ? [selected] : rows" not in js

    # 再次点击同一扇区/排行行取消选中并恢复全量列表
    assert "alreadyActive ? null : segmentIndex" in js

    # 扇区与排行行都带高亮样式类
    for text in [
        'const active = activeSegment.type === type && activeSegment.index === index ? " active" : ""',
    ]:
        assert js.count(text) == 2


def test_chart_detail_drawer_has_a_safe_header_and_light_backdrop():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    drawer = html.split('id="chart-detail-drawer"')[1].split("</aside>")[0]
    assert 'class="chart-detail-header"' in drawer
    assert 'class="chart-detail-heading"' in drawer
    assert 'class="drawer-close chart-detail-close"' in drawer
    assert ".chart-detail-header" in css
    assert ".chart-detail-close" in css
    assert "background: rgba(11, 24, 18, 0.05);" in css


def test_chart_detail_drawer_reserves_desktop_space_and_uses_mobile_overlay():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert "--chart-detail-drawer-width: clamp(320px, 28vw, 380px);" in css
    assert "body.chart-detail-open .app-shell" in css
    assert "padding-right: var(--chart-detail-drawer-width);" in css
    assert "@media (max-width: 1180px)" in css
    assert "body.chart-detail-open .app-shell" in css
    assert "padding-right: 0;" in css
    assert "width: min(100vw, 440px);" in css
    assert "overflow-y: auto;" in css


def test_chart_detail_drawer_closes_with_escape_backdrop_and_restores_trigger_focus():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="chart-detail-drawer" aria-hidden="true" role="dialog" aria-modal="true"' in html
    assert "let chartDetailTrigger = null;" in js
    assert "chartDetailTrigger = document.activeElement;" in js
    assert "chartDetailTrigger.focus();" in js
    assert "function trapChartDetailFocus" in js
    assert "setChartDetailBackgroundInert(true);" in js
    assert "setChartDetailBackgroundInert(false);" in js
    assert "function chartDetailBackgroundSections" in js
    assert 'document.querySelector(".sidebar")' in js
    assert 'document.querySelector(".workspace")' in js
    assert 'section === drawer.parentElement' in js
    assert 'event.key === "Escape"' in js
    assert "document.addEventListener(\"keydown\"" in js
    assert "#chart-detail-backdrop" in js


def test_chart_detail_keyboard_activation_and_escape_use_top_layer_priority():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'event.key === "Enter" || event.key === " "' in js
    assert 'event.target.closest("[data-chart-detail]")' in js
    listener = js.split('document.addEventListener("keydown", (event) => {')[1].split("  window.addEventListener")[0]
    assert listener.index("if (smartImportIsOpen())") < listener.index("if (rebuildBusinessDaysIsOpen())") < listener.index("if (chartDetailIsOpen())")
    assert listener.count("return;") >= 3


def test_chart_detail_mobile_backdrop_covers_the_full_viewport():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    mobile_css = css.split("@media (max-width: 900px)")[1]
    assert ".chart-detail-backdrop" in mobile_css
    assert "inset: 0;" in mobile_css


def test_chart_detail_backdrop_covers_desktop_app_shell_too():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    backdrop = css.split(".chart-detail-backdrop {")[1].split("}")[0]
    assert "inset: 0;" in backdrop
    assert "background: rgba(11, 24, 18, 0.05);" in backdrop


def test_featured_chart_legend_stacks_before_sidebar_narrow_layout_overflows():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    responsive_start = css.index("@media (max-width: 1180px)")
    responsive_end = css.index("@media (max-width: 1280px)")
    responsive_css = css[responsive_start:responsive_end]

    assert ".chart-panel.featured .chart-content" in responsive_css
    assert "grid-template-columns: minmax(0, 1fr)" in responsive_css
    assert ".legend-list" in responsive_css
    assert ".legend-row span:last-child" in responsive_css


def test_business_day_select_lives_in_topbar_and_reports_switch_errors():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    topbar = html.split('<header class="topbar">')[1].split("</header>")[0]
    assert 'id="business-day-select"' in topbar
    assert 'class="day-switcher"' not in html

    assert ".top-day-switcher" in css
    assert ".top-day-switcher select" in css

    assert "loadDashboardDay(event.target.value).catch" in js
    assert "业务日切换失败：" in js


def test_business_day_select_stays_in_sync_with_loaded_day_after_rebuild():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    # 下拉选项重建后必须回写 select.value，否则显示日与数据日脱节
    assert "select.value = stillExists ? activeBusinessDate" in js
    # 刷新看板时优先加载当前选中的业务日，而不是无条件跳回最新一天
    assert 'await loadDashboardDay(current || days[0].business_date)' in js


def test_tank_entry_has_an_explicit_save_button_with_feedback():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for text in [
        'id="save-tank-entry"',
        "保存油罐录入",
        "tank-save-feedback",
        "function saveTankEntry",
        "function validateTankEntryRows",
        "已保存",
        "非法数值",
    ]:
        assert text in js

    for text in [
        ".tank-save-bar",
        ".tank-save-feedback",
        ".tank-save-feedback.success",
        ".tank-save-feedback.error",
    ]:
        assert text in css


def test_shift_workbench_has_no_dead_gun_detail_entry_or_orphan_renderers():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "selected-gun-detail",
        "open-shift-detail",
        "close-shift-detail",
        "shift-detail-drawer",
        "gun-status-board",
        "renderGunStatusBoard",
        "renderGunEntryRows",
        "renderHandoverLedger",
        "renderShiftSummary",
        "renderHandoverOptions",
        "function renderDonut(",
    ]:
        assert text not in js


def test_topbar_has_a_station_switcher_bound_to_active_station():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    topbar = html.split('<header class="topbar">')[1].split("</header>")[0]
    assert 'id="station-select"' in topbar
    assert "top-station-switcher" in topbar
    assert 'id="station-switch-status"' in topbar
    assert 'id="station-card-name"' in html

    assert ".top-station-status" in css

    for text in [
        "function renderStationSwitcher",
        "function switchActiveStation",
        "active_station",
        "stations.map",
        "站点切换失败：",
        'station-card-name',
        'el("station-select")?.addEventListener("change"',
    ]:
        assert text in js


def test_upload_carries_the_active_station_and_names_it_in_the_result():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'form.append("station", station)' in js
    assert "业务日从表内时间识别，不使用文件名" in js


def test_dashboard_lists_source_batches_with_shared_delete_confirmation():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="source-batches-panel"' in html
    assert 'id="source-batches-list"' in html
    assert "来源文件" in html

    for text in [
        "function renderSourceBatches",
        "renderSourceBatches(payload.source_batches || [])",
        "renderSourceBatches([])",
        "data-delete-source",
        "function deleteSourceBatch",
        "function confirmBatchDeletion",
        "删除订单后需重新生成报表",
        "已删除来源记录",
    ]:
        assert text in js

    assert ".source-batches-panel" in css
    assert ".source-batches-list" in css


def test_settings_view_manages_stations_with_counts_and_delete_protection():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "站点管理",
        'id="station-manage-list"',
        'id="new-station-name"',
        'id="add-station"',
        'id="station-manage-status"',
    ]:
        assert text in html

    for text in [
        "function renderStationManagement",
        "function loadStationList",
        "function addStation",
        "function deleteStation",
        "/api/settings/stations",
        "business_day_count",
        "station-badge",
        "data-delete-station",
        "该站点已有业务日数据，无法删除",
    ]:
        assert text in js

    assert ".station-manage-row" in css
    assert ".station-badge" in css


def test_static_assets_bump_cache_buster_to_analytics_v2_ui_build():
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    assert html.count("v=20260731-analytics-v2-ui1") == 4
    assert "v=20260731-history-perf-fix1" not in html


def test_workflow_includes_live_order_dashboard_preview():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="live-order-dashboard"' in html
    assert "实时经营看板（订单数据）" in html
    assert "班报核对和正式报表仍待完成" in html
    assert "function renderLiveOrderDashboard" in js
    assert "PetrolWorkflow.shouldShowLiveDashboard(payload)" in js


def test_dashboard_hero_card_uses_real_previous_day_deltas():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    dashboard_panel = html.split('data-view="today"')[1].split('<section class="view-panel')[0]
    for text in [
        'class="hero-card"',
        'id="dashboard-hero"',
        'id="hero-paid"',
        'id="hero-volume"',
        'id="hero-orders"',
        'id="hero-recharge"',
        'id="hero-paid-delta"',
        'id="hero-volume-delta"',
        'id="hero-orders-delta"',
        'id="hero-recharge-delta"',
        'id="hero-context"',
        'id="hero-updated-at"',
        'id="hero-empty"',
        'id="hero-order-upload-trigger"',
        'id="hero-shift-upload-trigger"',
        "实收金额",
        "总销量",
        "油品订单数",
        "充值金额",
        "较前一日 —",
        "上传订单明细",
    ]:
        assert text in dashboard_panel

    # hero 位于趋势面板与双环图之前
    assert dashboard_panel.index("hero-card") < dashboard_panel.index("trend-panel") < dashboard_panel.index('data-chart-detail="oil"')

    # 写死的假环比已删除
    for fake in ["8.45", "6.32", "3.21", "12.18", "较昨日"]:
        assert fake not in html
        assert fake not in js
    assert 'id="kpi-' not in html
    assert 'el("kpi-' not in js

    for text in [
        "function renderHero",
        "function setDeltaBadge",
        "renderHero(payload)",
        "renderHero(null)",
        "payload?.previous_summary",
        "previous?.paid_amount",
        "previous?.total_volume_liters",
        "previous?.total_fuel_orders",
        "previous?.recharge_amount",
        "较前一日",
        "数据更新于",
        "hero-order-upload-trigger",
        "hero-shift-upload-trigger",
    ]:
        assert text in js

    # delta 全站统一正红负绿
    for text in [
        ".hero-card",
        ".hero-value",
        ".hero-sub-metrics",
        ".hero-meta",
        ".hero-empty",
        ".hero-upload-button",
        ".delta-badge",
        ".delta-badge.up",
        ".delta-badge.down",
        ".delta-badge.flat",
    ]:
        assert text in css
    delta_up_rule = css.split(".delta-badge.up")[1].split("}")[0]
    delta_down_rule = css.split(".delta-badge.down")[1].split("}")[0]
    assert "var(--color-error)" in delta_up_rule
    assert "var(--color-success)" in delta_down_rule
    assert ".up {\n  color: var(--color-error);" in css
    assert ".down {\n  color: var(--color-success);" in css


def test_dashboard_trend_chart_switches_series_via_legend_chips():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        'class="trend-panel"',
        "近期经营趋势",
        'class="trend-chip active" type="button" data-trend-series="volume"',
        'data-trend-series="amount"',
        'id="trend-chart"',
        "至少需要 2 个有订单数据的业务日",
    ]:
        assert text in html

    for text in [
        "function renderTrendChart",
        "function renderTrendLineSvg",
        "function smoothLinePath",
        "analytics?.forecast?.history",
        "points.slice(-14)",
        "activeTrendSeries",
        'data-trend-series',
        "trend-gridline",
        "trend-line",
        "trend-point",
        "String(point.date).slice(5)",
        "renderTrendChart(latestBusinessDayPayload?.analytics, latestSummary)",
        "renderTrendChart(payload.analytics, payload.summary)",
        "renderTrendChart(null, null)",
    ]:
        assert text in js

    for text in [
        ".trend-panel",
        ".trend-chip",
        ".trend-chip.active",
        ".trend-swatch",
        ".trend-chart-svg",
        ".trend-gridline",
        ".trend-line",
    ]:
        assert text in css


def test_donut_legends_render_as_ranked_lists_with_medals():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="oil-chart"' in html
    assert 'id="payment-chart"' in html

    for text in [
        "rank-list",
        "rank-row",
        "rank-medal rank-",
        "rank-index",
        "第${index + 1}名",
        "index < 3",
        "data-segment-index",
    ]:
        assert text in js

    for text in [
        ".rank-medal",
        ".rank-medal.rank-1",
        ".rank-medal.rank-2",
        ".rank-medal.rank-3",
        ".rank-index",
    ]:
        assert text in css


def test_dashboard_alerts_show_top_three_with_link_to_full_view():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    alerts_panel = html.split('<section class="alerts-panel">')[1].split("</section>")[0]
    assert 'class="alert-list compact"' in alerts_panel
    assert "全部 ›" in alerts_panel
    assert 'data-target-view="alerts"' in alerts_panel

    assert "warnings.slice(0, 3)" in js
    assert "alerts-detail" in js

    for text in [
        ".alert-list.compact li",
        ".alert-list.compact strong",
    ]:
        assert text in css


def test_analytics_v2_view_has_no_tabs_and_loads_module_before_app():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    analytics_panel = html.split('data-view="analytics"')[1].split('<section class="view-panel"', 1)[0]
    # 旧“销量预测 / 会员分析”Tab 已移除，页面为单列顺序布局
    for text in ["analytics-tabs", "data-analytics-tab", "data-analytics-section"]:
        assert text not in analytics_panel

    # 纯状态模块先于 app.js 加载，供 Node 单测与浏览器共用
    assert html.index("/analytics-ui.js") < html.index("/app.js")
    assert "PetrolAnalyticsUI.createState()" in js

    for text in [
        ".analytics-quality-bar",
        ".analytics-summary-grid",
        ".analytics-comparison-row",
        ".analytics-insight",
        ".analytics-segment-card",
        ".analytics-customer-row",
        ".analytics-customer-drawer",
        ".analytics-pin-dialog",
        ".analytics-pagination",
        "@media (max-width: 900px)",
        "prefers-reduced-motion",
    ]:
        assert text in css


def test_shift_report_panel_has_hero_style_info_bar():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for text in [
        "shift-hero",
        "shift-hero-main",
        "shift-hero-title",
        "shift-hero-time",
        "shift-hero-meta",
        "shift-hero-status",
        "confirm-badge confirmed large",
        "confirm-badge pending large",
        "确认人：",
        "shiftConfirmedBy",
    ]:
        assert text in js
    # 旧的平铺信息条已移除
    assert 'class="module-card shift-info-bar"' not in js

    # 双口径汇总改 metric 卡
    for text in ["caliber-metric", "caliberCard"]:
        assert text in js

    for text in [
        ".shift-hero",
        ".shift-hero-title",
        ".shift-hero-time",
        ".shift-hero-status",
        ".confirm-badge.large",
        ".shift-confirmer",
        ".caliber-metric",
        ".toast-root",
    ]:
        assert text in css

    # 逐枪泵码表：斑马纹 + 表头吸顶 + 漏传红行保留
    assert ".shift-gun-table tbody tr:nth-child(even):not(.missed-row) td" in css
    assert "position: sticky" in css
    assert ".shift-gun-table tr.missed-row td" in css


def test_history_rows_have_clear_completion_statuses():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "function historyStatusLabel",
        '"已完成"',
        '"待生成报表"',
        '"待确认"',
        '"待上传班报"',
    ]:
        assert text in js

    assert 'id="business-day-history-list"' in html


def test_settings_view_uses_customer_facing_groups():
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    settings_panel = html.split('data-view="settings"')[1]
    assert "station-management-card" in settings_panel
    assert settings_panel.index("<h2>站点管理</h2>") < settings_panel.index("<h2>业务日与核对规则</h2>") < settings_panel.index("<h2>本地数据与备份</h2>") < settings_panel.index("<summary>操作日志</summary>")
    assert "油枪、油罐和支付映射" in settings_panel
    assert 'id="settings-save-bar"' in settings_panel
    assert "settings-mapping-section station-management" not in settings_panel

    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert '.view-panel[data-view="settings"].active' in css


def test_unified_toast_feedback_and_button_loading_states():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "function showToast(kind, message)",
        "toast-root",
        "toast-text",
        "3500",
        "root.children.length >= 3",
        "function friendlyErrorMessage",
        "function toastError",
        "操作未成功，请检查数据后重试",
        "function withButtonLoading",
        "处理中…",
        'button.disabled = true',
    ]:
        assert text in js

    # 关键操作均叠加 toast（原位提示保留）
    for text in [
        "showToast(messageType, message)",
        'showToast("success", message)',
        'showToast("success", `${businessDate} 的非油品补录已保存。',
        'showToast("success", "站点配置已保存。")',
        'showToast("success", "报表已生成并开始下载。")',
        'showToast("success", `${activeBusinessDate} 班报已确认。',
        "toastError(",
    ]:
        assert text in js

    # 异步主按钮 loading 态
    for text in [
        'withButtonLoading(el("top-generate-reports"), generateReports)',
        'withButtonLoading(el("save-station-settings"), saveStationSettings)',
        'withButtonLoading(el("confirm-shift-report"), confirmShiftReport)',
        'withButtonLoading(button, () => fetchJson("/api/smart-import/commit"',
    ]:
        assert text in js

    for text in [".toast-root", ".toast.success", ".toast.error", ".toast.warning", ".toast.leaving"]:
        assert text in css
    assert "toast-root" not in html  # 容器由 JS 动态创建


def test_settings_view_has_open_data_dir_button():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    settings = html.split('data-view="settings"')[1]
    assert 'id="open-data-dir"' in settings
    assert "本地数据" in settings
    assert "async function openDataDir" in js
    assert "/api/system/open-data-dir" in js
    assert 'event.target.closest("#open-data-dir")' in js


def test_redesign_has_a_documented_product_design_system():
    root = STATIC.parents[2]
    product = (root / "PRODUCT.md").read_text(encoding="utf-8")
    design = (root / "DESIGN.md").read_text(encoding="utf-8")

    assert "## Register" in product
    assert "\nproduct\n" in product
    for text in [
        "可靠、清晰、克制",
        "#004B36",
        "#0A7D3A",
        "#F4F6F5",
        "#FFFFFF",
        "Firefox 115 ESR",
        "系统中文无衬线",
        "8–12px",
    ]:
        assert text in design


def test_history_uses_one_summary_request_and_dynamic_boundary_copy():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="history-boundary-note"' in html
    load_block = js.split("async function loadBusinessDayHistory", 1)[1].split(
        "function appendHistoryMetric", 1
    )[0]
    assert 'fetchJson("/api/business-day-history")' in load_block
    assert "Promise.all" not in load_block
    assert 'fetchJson("/api/business-days")' not in load_block
    assert 'renderEmptyState(list, "正在加载历史业务日"' in load_block
    assert "business_day_boundary" not in load_block
    assert "当前按 " in load_block
    assert "切分业务日；次日 " in load_block
    assert " 前的订单归前一业务日。可在系统设置修改。" in load_block

    render_block = js.split("function renderBusinessDayHistory", 1)[1].split(
        "async function loadBusinessDayHistory", 1
    )[0]
    assert "payload.order_count" in render_block
    assert "payload.source_count" in render_block
    assert "订单记录 " in render_block
    assert "数据来源 " in render_block


def test_history_detail_uses_light_mode_with_immediate_loading_and_stale_response_guard():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    open_block = js.split("async function openHistoricalBusinessDay", 1)[1].split(
        "async function deleteHistoricalSourceBatch", 1
    )[0]
    assert '"?include_analytics=false"' in open_block
    assert "historyDetailRequestToken" in open_block
    assert "list.hidden = true" in open_block
    assert "detail.hidden = false" in open_block
    assert 'renderEmptyState(target, "正在加载业务日详情"' in open_block
    assert "if (requestToken !== historyDetailRequestToken)" in open_block
    assert "list.hidden = false" in open_block
    assert "detail.hidden = true" in open_block
    assert "throw error" in open_block

    delete_block = js.split("async function deleteHistoricalSourceBatch", 1)[1].split(
        "function renderSourceBatches", 1
    )[0]
    assert "await openHistoricalBusinessDay(businessDate)" in delete_block
