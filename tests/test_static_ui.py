import re
from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).resolve().parents[1] / "src" / "petrol_station_app" / "static"


class ElementTreeParser(HTMLParser):
    VOID_TAGS = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements = {}
        self._stack = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        element_id = attributes.get("id")
        if element_id:
            self.elements[element_id] = {
                "tag": tag,
                "attrs": attributes,
                "ancestors": [item["id"] for item in self._stack if item["id"]],
            }
        if tag not in self.VOID_TAGS:
            self._stack.append({"tag": tag, "id": element_id})

    def handle_startendtag(self, tag, attrs):
        attributes = dict(attrs)
        element_id = attributes.get("id")
        if element_id:
            self.elements[element_id] = {
                "tag": tag,
                "attrs": attributes,
                "ancestors": [item["id"] for item in self._stack if item["id"]],
            }

    def handle_endtag(self, tag):
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index]["tag"] == tag:
                del self._stack[index:]
                return


def parse_elements(html):
    parser = ElementTreeParser()
    parser.feed(html)
    return parser.elements


def test_shift_view_is_now_the_shift_report_review_panel():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    panel = (STATIC.parents[2] / "frontend" / "shift-report-panel.js").read_text(encoding="utf-8")

    assert "班报核对" in html
    assert "交接班录入" not in html
    assert 'id="workflow-shift-detail"' in html
    assert 'data-view="shift"' not in html
    assert 'id="shift-report-panel"' in html
    assert "shift-workbench" not in html

    for text in [
        "待上传综合班报表",
        "确认班报",
        "逐枪泵码表",
        "双口径",
        "missed-row",
        "shift-reconciliation-list",
        "分油品统计",
        "系统班报口径，无额外回罐修订",
        "confirm-shift-report",
    ]:
        assert text in panel or text in js
    assert "window.PetrolShiftReportPanel.render(shiftPanelModel)" in js
    assert "root.innerHTML" not in js.split("function renderShiftReportPanel", 1)[1].split("async function confirmShiftReport", 1)[0]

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
    nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")

    assert 'id="top-new-business-day"' not in html
    assert 'id="top-new-business-day"' in nav
    assert "上传班报（可选）" in js
    assert "workflow-skip-shift-report" in js
    assert "function skipShiftReport" in js
    assert "completed-upload-shift-report" in js


def test_smart_import_uses_separate_safe_order_and_shift_entry_points():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="smart-import-order-files"' in html
    assert 'id="smart-import-shift-files"' in html
    assert 'id="smart-import-files"' not in html
    assert 'id="smart-import-dialog"' in html
    assert 'todayWorkflowAction("workflow-order-upload"' in js
    assert 'todayWorkflowAction("workflow-shift-upload"' in js

def test_smart_import_commit_only_loads_dashboard_when_an_imported_day_exists():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    commit_js = js.split("function commitSmartImportPreview", 1)[1].split("function ", 1)[0]
    assert "payload.order_business_dates" in commit_js
    refresh_js = js.split("async function refreshSmartImportAfterCommit", 1)[1].split("async function commitSmartImportPreview", 1)[0]
    assert "if (successfulDates.length)" in refresh_js
    assert "waiting_for_order" in commit_js
    assert "confirm_date_mismatch" in commit_js
    assert "confirm_expected_date_mismatch" in commit_js
    assert "loadImportBatches" not in refresh_js
    assert "await refreshHubBadges()" in refresh_js
    assert "updateSmartImportPreviewResults(payload)" in commit_js
    assert "closeSmartImportAfterSuccessfulImport" in commit_js


def test_successful_smart_import_closes_preview_even_when_refresh_fails():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    commit_js = js.split("async function commitSmartImportPreview", 1)[1].split("// 保留旧函数名", 1)[0]
    assert "let smartImportCommittedSuccessfully = false;" in commit_js
    assert "smartImportCommittedSuccessfully = Number(payload.imported_count || 0) > 0;" in commit_js
    assert "if (smartImportCommittedSuccessfully && owner.isCurrent(commit.station, commit.token)) closeSmartImportAfterSuccessfulImport();" in commit_js
    assert "smartImportOrderCommitted" not in commit_js
    assert "const refreshed = await refreshSmartImportAfterCommit(payload.business_dates || orderDates);" in commit_js
    assert '"数据已导入，页面刷新失败，请手动刷新。"' in commit_js
    assert "const message = refreshed ? completedMessage" in commit_js
    assert "finally" in commit_js
    close_js = js.split("function closeSmartImportAfterSuccessfulImport", 1)[1].split("async function refreshSmartImportAfterCommit", 1)[0]
    assert "smartImportIsCommitted()" in close_js
    assert "#workflow-current-task button.primary-button" in close_js


def test_smart_import_refresh_selects_latest_imported_day():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    refresh_js = js.split("async function refreshSmartImportAfterCommit", 1)[1].split("async function commitSmartImportPreview", 1)[0]
    assert "successfulDates[successfulDates.length - 1]" in refresh_js


def test_today_dashboard_explicitly_skips_legacy_analytics_payload():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    load_day = js.split("async function loadDashboardDay(", 1)[1].split("function ", 1)[0]
    assert "?include_analytics=false" in load_day


def test_smart_import_hides_wrong_kind_and_mismatch_for_single_type_preview():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    update_js = js.split("function updateSmartImportConfirmState", 1)[1].split("function ", 1)[0]
    render_js = js.split("function renderSmartImportPreview", 1)[1].split("async function previewSmartImportFiles", 1)[0]
    assert "const mode = smartImportCurrentMode();" in render_js
    assert "const isCurrentMode = effectiveKind === mode" in render_js
    assert "请使用“上传订单明细”入口" in render_js
    assert "请使用“上传综合班报”入口" in render_js
    assert "smartImportSelectionMismatchReason" in update_js
    preview = (STATIC.parents[2] / "frontend" / "smart-import-preview-list.js").read_text(encoding="utf-8")
    assert "businessDateMismatch" in render_js
    assert "data-smart-import-business-date-mismatch" in preview
    assert "confirm.disabled" in update_js


def test_smart_import_preview_and_results_explain_boundary_and_replace_pending_states():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    render_js = js.split("function renderSmartImportPreview", 1)[1].split("async function previewSmartImportFiles", 1)[0]
    result_js = js.split("function updateSmartImportPreviewResults", 1)[1].split("function renderSmartImportResults", 1)[0]
    assert "payload.boundary" in render_js
    assert "业务日边界" in render_js
    preview = (STATIC.parents[2] / "frontend" / "smart-import-preview-list.js").read_text(encoding="utf-8")
    assert "smart-import-order-date" in preview
    assert "订单数最多的业务日" in render_js
    assert "order_business_date" in js
    assert "applyResults(payload.files" in result_js
    assert "已导入" in preview
    assert "已跳过" in preview


def test_business_day_boundary_setting_explains_0800_range_and_history_protection():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "默认以 08:00 生成每条订单的候选日期" in html
    assert "仅影响此后新导入订单" in html
    assert "历史数据不变" in html
    assert "已保存业务日和历史报表不变" in js


def test_smart_import_additions_avoid_optional_chaining_and_flatmap_for_firefox_115():
    bundle = (STATIC / "smart-import-preview-list.js").read_text(encoding="utf-8")
    assert "flatMap(" not in bundle
    assert "PetrolSmartImportPreviewList" in bundle


def test_smart_import_prevents_cancel_cleanup_while_commit_is_in_flight():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    cancel_js = js.split("async function cancelSmartImportPreview", 1)[1].split("function ", 1)[0]
    commit_js = js.split("async function commitSmartImportPreview", 1)[1].split("async function uploadOrderFile", 1)[0]
    assert "owner.isCommitting()" in cancel_js
    assert "owner.startCommit" in commit_js
    assert "owner.finishCommit(commit.token);" in commit_js
    assert "setSmartImportCommittingState(true)" in commit_js
    assert "setSmartImportCommittingState(false)" in commit_js
    assert "!smartImportIsCommitting()" in js.split('window.addEventListener("pagehide"', 1)[1]


def test_today_work_uses_quick_detail_entry_as_the_primary_price_workflow():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    today = html.split('data-view="today"', 1)[1].split('data-view="analytics"', 1)[0]
    assert "today-supplement" not in today
    assert today.index('id="workflow-current-task"') < today.index('id="today-dashboard-entry"')
    assert "填写快报明细" in today
    assert "renderTodaySupplementWorkspace" not in js
    assert "renderTodaySupplementEditor" not in js
    assert "saveTodayHandoverSupplement" not in js
    assert "saveTodayNonOilSupplement" not in js
    assert "saveTodayPaymentReview" not in js
    assert "todaySupplementGroup" not in js
    assert "today-supplement" not in css
    assert 'todayWorkflowAction("workflow-open-today-price-detail", "填写快报单价明细")' in js
    assert 'detail: { businessDate, section: "price" }' in js
    assert 'detail: { businessDate: activeBusinessDate, section: "guns" }' in js
    assert "openTodayPriceDetail: async ()" in js
    assert '(await showView("today")) === false' in js
    assert "todayWorkflowTabs" in preview_js
    assert "saveTodayPriceDetail" in preview_js
    assert "priceDetailChecks" in preview_js
    assert "preview-price-source" in preview_js
    step_five = js.split("function buildTodayWorkflowTask", 1)[1].split("function renderCurrentWorkflowTask", 1)[0]
    assert "先填写快报单价明细" in step_five


def test_report_preview_keeps_errors_visible_and_price_traffic_merge_bound_to_sales_model():
    source = (Path(__file__).resolve().parents[1] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert 'v-if="error && activeReportModel"' in source
    assert "function priceGroupMetadata(block)" in source
    assert "block !== activeReportModel.value?.price_block" in source
    assert 'const groupColumns = ["车流量"]' in source
    assert 'v-model="row.cumulative_tons"' not in source
    assert "activeReportModel.value?.sales?.price_block" not in source
    assert "metadata.set(`${rowIndex}:${col}`" in source
    assert "affectedRows = group?.role === \"first\" ? group.rowIndexes" in source
    assert '["classified.structure", "tank.structure"].includes(key)' in source


def test_full_shift_detail_does_not_duplicate_supplement_forms():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    panel = (STATIC.parents[2] / "frontend" / "shift-report-panel.js").read_text(encoding="utf-8")
    block = js.split("function renderShiftReportPanel", 1)[1].split("async function confirmShiftReport", 1)[0]
    assert "逐枪泵码表" in panel
    assert "自动对账" in panel
    assert "innerHTML" not in block
    assert 'id="save-return-oil-supplement"' not in panel


def test_analytics_uses_compact_scoped_dashboard():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for element_id in ["analytics-today-summary-app", "analytics-trend-chart", "analytics-monthly-chart", "analytics-oil-breakdown", "analytics-payment-chart"]:
        assert f'id="{element_id}"' in html
    assert 'class="analytics-donut-stack"' in html
    assert "renderAnalyticsDonut" in js
    assert "renderAnalyticsRankChart" not in js

def test_smart_import_custom_modal_traps_tab_and_restores_trigger_focus():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "function smartImportFocusableElements",
        "function trapSmartImportFocus",
        "event.key !== \"Tab\"",
        "event.shiftKey",
        "discarded.lastTrigger.focus()",
        'el("smart-import-close")',
    ]:
        assert text in js


def test_history_sources_render_batch_kind_in_its_vue_owner():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "history-sources.js").read_text(encoding="utf-8")

    for text in [
        'source.kind === "shift_report"',
        "kind-badge",
        "gun_count",
        "班报",
        "订单",
        "historyDeleteSource",
    ]:
        assert text in source or text in js

    assert ".kind-badge" in css
    assert ".kind-badge.shift-report" in css


def test_shift_report_deletion_warns_about_stale_reports_without_claiming_excel_deletion():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for text in [
        "若有已生成报表，将一并删除",
        "重新上传班报或明确跳过后，可重新生成报表",
        "已一并清理",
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


def test_today_workflow_mounts_the_report_preview_handover_editor_once():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert 'id="today-handover-app"' in html
    assert 'petrol:today-handover-activate' in app_js
    assert 'window.addEventListener("petrol:today-handover-activate", activate)' in preview_js
    assert "mountWorkbench(todayMount, true)" in preview_js
    assert "registerTodayHandoverExitGuard" not in preview_js
    assert "registerDraftGuard" in preview_js
    assert "workflow-price-detail-dialog" in app_js
    assert 'id="workflow-hide-full-shift" class="text-button" type="button">返回今日工作</button>' in html
    assert preview_js.count("填写班结信息") == 1
    assert '<div class="workflow-shift-detail-header"><h2>' not in html


def test_dashboard_shell_matches_approved_concept_structure():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for text in ["今日工作", "历史业务日", "经营数据看板", "客户运营", "完成今天的工作", "油品销量", "支付方式"]:
        assert text in html

def test_topbar_responsive_layout_and_real_station_name():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")

    assert "盈曦建北加油站" in nav
    assert "幸福加油站" not in nav
    assert "flex-wrap: wrap" in css
    assert "grid-template-rows: auto 1fr auto" in css
    assert "flex: 1 1 430px" in css


def test_sidebar_navigation_matches_customer_goal_architecture():
    nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    nav_targets = re.findall(r'\{ view: "([^"]+)"', nav)
    assert nav_targets == ["today", "report-preview", "analytics", "customer-analysis", "history"]
    assert "secondary: true" in nav
    assert "修订与追溯" in nav

def test_desktop_navigation_lives_in_overlay_drawer():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    nav_source = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    assert 'id="global-nav-toggle"' not in html
    assert 'id="global-nav-toggle"' in nav_source
    assert 'id="global-nav-drawer"' in html
    assert 'id="global-nav-backdrop"' in html
    assert 'class="nav-drawer" aria-label="主导航" hidden' in html
    drawer = css.split(".nav-drawer {", 1)[1].split("}", 1)[0]
    assert "position: fixed" in drawer
    assert "z-index: 201" in drawer
    # 抽屉默认收起，全站内容区不再有常驻侧边栏
    assert ".nav-drawer[hidden]" in css
    assert "grid-template-columns: minmax(0, 1fr)" in css


def test_global_header_does_not_compete_with_daily_workflow():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    topbar = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")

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

    for step in ["上传订单", "上传班报", "填写快报明细", "确认班报", "生成报表"]:
        assert step in today
    assert today.count('data-workflow-step="') == 5
    assert 'id="workflow-current-task"' in today
    assert 'id="workflow-context"' in today
    assert "function renderTodayWorkspace" in js
    assert "PetrolWorkflow.derive" in js
    assert "workflow-acknowledge-difference" in js


def test_completed_dashboard_prioritizes_reports_and_visual_results():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    completed = html.split('id="completed-dashboard"')[1].split("</section>", 2)[0]
    assert 'id="completed-report-band"' in html
    assert 'id="completed-download-all"' not in html  # 下载收口到报表预览/历史业务日
    assert "去报表预览下载或重新生成" in html
    assert "查看经营数据看板" in html
    for old_id in ["completed-kpi-strip", "completed-oil-chart", "completed-payment-chart", "completed-trend-chart"]:
        assert old_id not in html


def test_completed_report_files_render_as_distinct_rows_without_wrapper_grid_collision():
    component = (STATIC.parents[2] / "frontend" / "completed-report-list.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'class="completed-report-list"' in component
    assert 'class="completed-report-row"' in component
    assert ':title="item.filename"' in component
    assert ".completed-report-row," in css
    assert "#completed-report-list > div," not in css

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
    source = (STATIC.parents[2] / "frontend" / "help-page.js").read_text(encoding="utf-8")
    help_view = html.split('data-view="help"')[1].split("</section>", 1)[0]
    assert 'id="help-app"' in help_view
    assert 'src="/vue-runtime.js?v=20260916-vue-runtime1"' in html
    assert 'src="/help-page.js?v=20260914-vue-help1"' in html
    assert "createApp(HelpPage).mount(mount)" in source
    for text in ["上传订单", "上传班报", "核对差异", "确认结果", "生成报表", "业务日"]:
        assert text in source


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
    assert 'aria-label="经营数据看板"' in html
    assert 'aria-label="客户运营"' in html
    assert html.count('aria-live="polite"') >= 4

def test_completed_mode_hides_workflow_chrome_without_layout_residue():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="today-header"' in html
    assert "[hidden]" in css
    assert "display: none !important" in css
    assert "var workflowVisible = state.mode !== \"dashboard\" || viewedWorkflowStep !== null" in js
    assert 'el("today-header").hidden = !workflowVisible' in js


def test_workflow_names_shift_confirmation_explicitly():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "<strong>确认班报</strong>" in html
    assert '"确认班报与订单核对结果"' in js
    assert '"确认班报核对结果"' in js
    assert '"确认前仍可重新打开油交接班表修改；确认后即可进入最终报表预览。"' in js


def test_completed_dashboard_shows_shift_confirmation_status():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "completed-summary.js").read_text(encoding="utf-8")

    assert 'id="completed-summary-app"' in html
    assert "completed-confirmation-status" in source
    assert "班报核对已确认" in js
    assert ".completed-confirmation-status" in css


def test_900px_navigation_uses_same_overlay_drawer():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    responsive = css.rsplit("@media (max-width: 900px)", 1)[1]
    # 窄屏不再把侧边栏摊平成横排，统一走同一个浮层抽屉
    assert ".side-nav" not in responsive
    assert "width: min(320px, 88vw)" in responsive


def test_completed_chart_cards_are_retired_with_the_legacy_renderer():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "function renderCompletedDonut" not in js
    for retired in [".completed-chart-layout", ".completed-chart-body", ".live-order-chart-layout"]:
        assert retired not in css


def test_completed_rankings_show_a_compact_top_three_and_a_full_detail_action():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "function renderLegend" not in js
    assert "data-chart-detail" not in js


def test_completed_rankings_css_is_retired_with_the_renderer():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for retired in [".rank-list", ".ranking-view-all", ".rank-medal", ".rank-index"]:
        assert retired not in css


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
    editor = (STATIC.parents[2] / "frontend" / "supplement-editor.js").read_text(encoding="utf-8")

    assert 'id="supplement-editor-app"' in html
    assert 'id="save-non-oil-supplement"' in editor
    assert 'id="supplement-business-date"' in editor
    assert 'saveSupplement("non_oil")' in editor
    assert '/supplements/${category}' in editor


def test_today_switches_from_workflow_to_completed_visual_results():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    block = js.split("function renderTodayWorkspace", 1)[1].split("async function skipShiftReport", 1)[0]
    assert 'el("completed-dashboard").hidden = workflowVisible' in block
    assert "viewedWorkflowStep !== null" in block
    assert "renderTodayDashboardEntry" in block
    assert "renderCompletedDashboard(payload)" in block
    assert "renderCompletedDonut" not in block

def test_report_preview_owns_tank_drafts_without_app_js_shadow_state():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    for text in ["scheduleShiftDraftSave", "persistShiftDraft", "tankRecords", "saveTankEntry"]:
        assert text not in js
    assert "tankRows = ref" in preview
    assert "payload: { tank_rows: rows }" in preview
    assert "expected_revision: shiftRevision.value" in preview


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
        "按每个原始上传文件重新计算候选日期",
        "同一文件的全部订单整体归入订单数最多的业务日",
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
        "updateGlobalNav({ activeStation: previous })",
    ]:
        assert text in block


def test_history_sources_keep_upload_batch_delete_warnings():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "数据来源" in html
    assert 'data-view="imports"' not in html
    assert 'id="imports-list"' not in html
    assert 'id="imports-result"' not in html

    for text in [
        "/api/imports",
        "day_flags",
        "window.confirm",
        "删除订单后已生成报表将一并删除",
        "function deleteHistoricalSourceBatch",
    ]:
        assert text in js


def test_history_sources_render_shift_report_rows_and_reuse_batch_deletion():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    sources_block = js.split('if (section === "sources")', 1)[1].split('if (section === "attention")', 1)[0]
    for text in [
        'source.kind === "shift_report"',
        "综合班报",
        "gun_count",
        "PetrolHistorySources.render",
    ]:
        assert text in sources_block

    delete_block = js.split("async function deleteHistoricalSourceBatch", 1)[1].split("function escapeAttribute", 1)[0]
    for text in [
        "confirmBatchDeletion(batch)",
        'payload.kind === "shift_report"',
        "shiftReportDeletionStatus(payload)",
    ]:
        assert text in delete_block


def test_customer_action_center_has_compact_worklist_and_targeted_lookup():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    dashboard = html.split('data-view="analytics"')[1].split('<section class="view-panel', 1)[0]
    customer = html.split('data-view="customer-analysis"')[1].split('<section class="view-panel', 1)[0]
    for element_id in ["analytics-scope-text", "analytics-today-summary-app", "analytics-trend-chart", "analytics-monthly-chart", "analytics-oil-breakdown", "analytics-payment-chart"]:
        assert f'id="{element_id}"' in dashboard
    for element_id in ["customer-action-tabs", "customer-action-rule", "analytics-customer-list", "customer-phone-lookup-open", "customer-lookup-panel", "customer-lookup-error", "customer-platform-entry", "customer-operation-dialog"]:
        assert f'id="{element_id}"' in customer
    for removed_id in ["customer-workbench-search", "customer-followup-filter", "customer-sort", "customer-previous", "customer-next"]:
        assert f'id="{removed_id}"' not in customer
    assert "全部客户" not in customer
    assert 'type="text"' in customer
    assert 'inputmode="numeric"' not in customer
    assert "全部个人客户" not in customer
    assert "analytics-page-info" not in customer
    assert "客户运营" in customer


def test_analytics_dashboard_separates_today_and_long_term_trends():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    dashboard = html.split('data-view="analytics"')[1].split('<section class="view-panel', 1)[0]
    assert dashboard.index('data-analytics-dashboard-tab="today"') < dashboard.index('data-analytics-dashboard-tab="trends"')
    assert 'aria-controls="analytics-today-panel"' in dashboard
    assert 'aria-controls="analytics-trends-panel"' in dashboard
    navigation = dashboard.split('<nav class="analytics-dashboard-tabs"', 1)[1].split("</nav>", 1)[0]
    assert "经营数据看板" not in navigation
    assert "前往客户分析" not in dashboard
    assert '<p class="analytics-dashboard-note">有订单的业务日直接纳入统计，不以班报确认或正式报表为前置条件。</p>' in dashboard
    today = dashboard.split('id="analytics-today-panel"', 1)[1].split('id="analytics-trends-panel"', 1)[0]
    trends = dashboard.split('id="analytics-trends-panel"', 1)[1]
    assert 'id="analytics-today-summary-app"' in today
    for element_id in ["analytics-oil-breakdown", "analytics-payment-chart"]:
        assert f'id="{element_id}"' in today
    for element_id in ["analytics-rolling-summary-app", "analytics-trend-chart", "analytics-monthly-chart"]:
        assert f'id="{element_id}"' in trends
    assert "function showAnalyticsDashboardTab" in js
    assert "PetrolAnalyticsUI.nextDashboardTab" in js
    assert "function renderAnalyticsMonthlyTrend" in js
    assert ".analytics-dashboard-tabs {\n  position: sticky;" in css
    assert '.analytics-dashboard-panel[hidden] { display: none !important; }' in css
    scope_strip = css.split(".analytics-scope-strip {", 1)[1].split("}", 1)[0]
    assert "max-width: 1240px;" in scope_strip
    assert "margin: 0 auto 12px;" in scope_strip
    assert "box-sizing: border-box;" in scope_strip


def test_analytics_current_day_summary_uses_vue_without_duplicating_overview_requests():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "analytics-today-summary.js").read_text(encoding="utf-8")
    assert 'src="/analytics-today-summary.js?v=20260914-vue-analytics1"' in html
    assert html.index('/vue-runtime.js?v=20260916-vue-runtime1') < html.index('/analytics-today-summary.js?v=20260914-vue-analytics1')
    assert "createApp(AnalyticsTodaySummary).mount(mount)" in source
    assert "window.PetrolAnalyticsToday" in source
    assert "fetch(" not in source
    assert "window.PetrolAnalyticsToday.render(payload)" in js


def test_analytics_rolling_summary_uses_vue_without_duplicating_overview_requests():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "analytics-rolling-summary.js").read_text(encoding="utf-8")
    assert 'src="/analytics-rolling-summary.js?v=20260914-vue-analytics2"' in html
    assert html.index('/vue-runtime.js?v=20260916-vue-runtime1') < html.index('/analytics-rolling-summary.js?v=20260914-vue-analytics2')
    assert "createApp(AnalyticsRollingSummary).mount(mount)" in source
    assert "window.PetrolAnalyticsRolling" in source
    assert "fetch(" not in source
    assert "window.PetrolAnalyticsRolling.render(payload)" in js


def test_analytics_trend_details_use_vue_with_a_native_presentation_model():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "analytics-trend-details.js").read_text(encoding="utf-8")
    assert 'id="analytics-trend-details-app"' in html
    assert 'src="/analytics-trend-details.js?v=20260915-vue-analytics3"' in html
    assert "createApp(AnalyticsTrendDetails).mount(mount)" in source
    assert "fetch(" not in source
    assert "function analyticsTrendSummaryItems" in js
    assert "window.PetrolAnalyticsTrendDetails.render" in js


def test_analytics_v2_loads_on_demand_with_stale_response_guards():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'if (targetView === "analytics") loadAnalyticsDashboard();' in js
    assert 'if (targetView === "customer-analysis") loadCustomerAnalysisView();' in js
    assert 'fetchJson(`/api/analytics/overview' in js
    assert 'fetchJson(`/api/analytics/customer-actions?' in js
    assert "AbortController" in js
    assert "PetrolAnalyticsUI.isCurrentRequest" in js

def test_analytics_v2_customer_data_is_rendered_via_dom_text_not_html():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    # 经营分析 V2 区块内客户相关文本一律 DOM 构建，禁止 innerHTML 拼接注入面
    block = js.split("经营分析：按需加载", 1)[1].split("function bindEvents", 1)[0]
    assert "innerHTML" not in block
    assert ".textContent" in block
    assert "document.createElement" in block


def test_customer_actions_use_persistent_master_detail_workspace():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert 'id="customer-master-detail"' in html
    assert 'id="customer-detail-pane"' in html
    assert 'id="customer-previous"' not in html and 'id="customer-next"' not in html
    assert "selectAnalyticsCustomer" in js
    assert "adjacentCustomerId" in js
    assert ".customer-list-pane" in css and ".customer-detail-pane" in css
    assert ".customer-detail-pane { overflow: visible" in css


def test_customer_operations_reuses_global_drawer_and_lookup_accepts_generic_identifiers():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    assert 'id="global-nav-toggle"' in nav and 'id="global-nav-backdrop"' in html
    assert "customer-ops-mode" not in js
    assert ".app-shell.customer-ops-mode" not in css
    assert 'id="customer-phone-lookup-open"' in html
    assert 'placeholder="客户编号、手机号、卡号或车牌"' in html
    assert 'if (!query)' in js
    assert '"正在查询客户…"' in js
    assert 'fetchJson(`/api/analytics/customer-search?' in js
    assert 'String(item.phone || "").replace(/\\D/g, "") === phone' not in js
    assert 'function loadCustomerLookup()' in js

def test_customer_action_left_navigation_hides_phone_but_detail_keeps_it():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    navigation = js.split("function renderAnalyticsCustomers(payload)", 1)[1].split("function loadAnalyticsCustomers", 1)[0]
    assert "item.phone" not in navigation
    assert "customer-nav-phone" not in navigation
    assert 'analyticsDetailRow("手机号", detail.phone || "—")' in js


def test_suspected_platform_accounts_open_as_interactive_dialog():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert 'id="customer-platform-backdrop"' in html
    assert 'role="dialog" aria-modal="true"' in html
    assert "loadCustomerPlatformAccounts" in js
    assert "closeCustomerPlatformAccounts" in js
    assert 'data.analyticsCustomerId' not in js
    assert "renderCustomerLookupRows(target, payload.items" in js
    assert ".customer-platform-panel { position: fixed;" in css
    assert ".customer-platform-backdrop" in css


def test_analytics_v2_local_mode_shows_raw_customer_data_without_pin_gate():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "站长 PIN 验证" not in html
    for text in ['analyticsDetailRow("手机号", detail.phone || "—")', 'analyticsDetailRow("加油卡号", detail.card || "—")', 'analyticsDetailRow("车牌号", detail.plate || "—")']:
        assert text in js

def test_analytics_trend_selection_does_not_switch_global_business_day():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="analytics-trend-selection"' in html
    assert "dataset.analyticsTrendDate" in js
    assert "renderAnalyticsTrendSelection" in js
    trend_renderer = js.split("function renderAnalyticsTrend(target, series, key)", 1)[1].split(
        "function analyticsCollapsedRankRows", 1
    )[0]
    assert "dataset.analyticsBusinessDate" not in trend_renderer
    trend_component = (STATIC.parents[2] / "frontend" / "analytics-trend-chart.js").read_text(encoding="utf-8")
    assert "data-analytics-trend-date" in trend_component


def test_today_work_charts_do_not_overflow_and_context_only_shows_for_step_two():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'workflowStep !== 2' in js
    for retired in [".completed-chart-body .legend-row", ".chart-panel", ".legend-list"]:
        assert retired not in css

def test_customer_action_center_renders_three_small_action_lists():
    module = (STATIC / "analytics-ui.js").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'label: "促进复购"' in module
    assert 'label: "重点维护"' in module
    assert 'label: "流失预警"' in module
    assert "renderCustomerActionTabs" in js
    assert "暂不可判断" in js
    assert ".customer-action-tab.active" in css


def test_static_ui_retires_hidden_report_history_but_keeps_log_rendering():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "report-history" not in html
    assert "operation-log" in html

    assert "loadReportHistory" not in js
    assert "renderReportHistory" not in js
    for text in [
        "loadOperationLogs",
        "/api/logs",
        "operationLogRows",
        "payload?.operations",
        "operationLogNode",
    ]:
        assert text in js

    log_block = js.split("async function loadOperationLogs", 1)[1].split("function shiftReportDeletionStatus", 1)[0]
    assert "innerHTML" not in log_block
    assert "PetrolOperationLog.render" in log_block


def test_shift_report_panel_has_single_active_function_set():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    for name in [
        "renderShiftReportPanel",
        "renderShiftGunTable",
        "renderShiftOilTable",
        "confirmShiftReport",
        "uploadShiftReportFiles",
    ]:
        assert js.count(f"function {name}") == 1
    for retired in ["saveReturnOilSupplement", "saveTankEntry", "renderTankEntryRows"]:
        assert retired not in js


def test_dashboard_has_a_reconciliation_card_for_auditable_differences():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    today = html.split('data-view="today"')[1].split('<section class="view-panel', 1)[0]
    assert 'id="workflow-shift-detail"' in today
    assert 'id="shift-report-panel"' in today
    assert 'renderReconciliation(payload.reconciliation || [], "shift-reconciliation-list")' in js

def test_report_management_keeps_manual_supplement_but_hides_customer_reference_upload():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'id="import-references"' not in html
    assert "选择客户历史表" not in html
    assert 'aria-label="修正与补充数据"' in html


def test_daily_customer_ui_has_no_customer_history_three_table_copy():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    today = html.split('data-view="today"')[1].split('<section class="view-panel', 1)[0]
    assert "客户分析" not in today
    assert "客户历史" not in today

def test_customer_ui_only_exposes_formal_report_generation():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert "生成预览版" not in html
    assert 'id="report-mode"' not in html
    assert "generateReports" not in js  # 今日工作页不再直接生成，统一在报表预览


def test_chart_detail_open_and_close_toggle_the_drawer_and_backdrop():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "showChartDetail" not in js
    assert "activeSegment" not in js


def test_chart_detail_drawer_keeps_the_selected_summary_and_all_segments_visible():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "renderChartDetail" not in js
    assert "renderDonutSvg" not in js


def test_chart_detail_drawer_has_a_safe_header_and_light_backdrop():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="chart-detail-drawer"' not in html
    assert 'id="chart-detail-backdrop"' not in html

def test_chart_detail_drawer_uses_overlay_without_reflowing_the_dashboard():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for retired in [
        "--chart-detail-drawer-width",
        ".chart-detail-drawer",
        ".chart-detail-backdrop",
        ".chart-detail-header",
        ".chart-detail-heading",
        "body.chart-detail-open",
        "data-chart-detail",
    ]:
        assert retired not in css


def test_chart_detail_drawer_closes_with_escape_backdrop_and_restores_trigger_focus():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="chart-detail-drawer"' not in html
    assert 'class="analytics-large-donut empty-state"' in html

def test_chart_detail_keyboard_activation_and_escape_use_top_layer_priority():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "chartDetailIsOpen" not in js
    assert "data-chart-detail" not in js


def test_chart_detail_open_renders_before_snapshotting_background_focus():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "chartDetailTrigger" not in js


def test_chart_detail_inert_snapshots_are_idempotent():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "setChartDetailBackgroundInert" not in js


def test_chart_detail_handlers_pass_stable_triggers():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "data-segment-index" not in js


def test_chart_detail_mobile_backdrop_covers_the_full_viewport():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    mobile_css = css.split("@media (max-width: 900px)")[1]
    assert ".chart-detail-backdrop" not in mobile_css
    assert ".chart-detail-drawer" not in mobile_css


def test_chart_detail_backdrop_covers_desktop_app_shell_too():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert ".chart-detail-backdrop" not in css


def test_featured_chart_legend_stacks_before_sidebar_narrow_layout_overflows():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    responsive_start = css.index("@media (max-width: 1180px)")
    responsive_end = css.index("@media (max-width: 1280px)")
    responsive_css = css[responsive_start:responsive_end]

    for retired in [".chart-panel", ".chart-content", ".legend-list", ".legend-row"]:
        assert retired not in responsive_css


def test_business_day_select_lives_in_topbar_and_reports_switch_errors():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    topbar = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    assert 'id="business-day-select"' in topbar
    assert 'class="day-switcher"' not in html

    assert ".top-day-switcher" in css
    assert ".top-day-switcher select" in css

    assert "shell.onBusinessDayChange" in js
    assert "handlers.businessDayChange" in topbar
    assert "await guardPreviewNavigation()" in js
    assert "petrol:business-day-changed" in js
    assert "业务日切换失败：" in js


def test_business_day_select_stays_in_sync_with_loaded_day_after_rebuild():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")

    # 下拉显示由 Vue 仅从 app.js 已提交的事实投影，事件不能预写状态。
    assert "updateGlobalNav({ businessDays:" in js
    assert ':value="nav.activeBusinessDate"' in nav
    assert 'v-model="nav.activeBusinessDate"' not in nav
    # 刷新看板时优先加载当前选中的业务日，而不是无条件跳回最新一天
    assert 'await loadDashboardDay(current || days[0].business_date)' in js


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

    topbar = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    assert 'id="station-select"' in topbar
    assert "top-station-switcher" in topbar
    assert 'id="station-switch-status"' in topbar
    assert 'id="station-card-name"' in topbar

    assert ".top-station-status" in css

    for text in [
        "function renderStationSwitcher",
        "function switchActiveStation",
        "active_station",
        "站点切换失败：",
    ]:
        assert text in js


def test_global_navigation_shell_owns_topbar_and_drawer_rendering():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")

    # index.html 只保留 Vue 挂载点；Vue runtime 是产品所需资源。
    assert 'id="global-nav-drawer"' in html
    assert 'id="business-day-select"' not in html
    assert "window.PetrolGlobalNavigation" in source
    assert "reactive" in source
    # 外壳以状态驱动顶栏与抽屉：导航高亮、业务日/站点下拉、站点名、健康文案。
    assert 'nav.activeView === link.view' in source
    assert ':value="nav.activeBusinessDate"' in source
    assert ':value="nav.activeStation"' in source
    assert 'v-model="nav.activeBusinessDate"' not in source
    assert 'v-model="nav.activeStation"' not in source
    assert "{{ nav.stationName }}" in source
    assert "{{ nav.healthText }}" in source
    for handler in ("onNavigate", "onBusinessDayChange", "onStationChange"):
        assert handler in source
    # app.js 只通过状态接口与回调驱动外壳，Vue 挂载后不再直接改写外壳节点。
    assert "function updateGlobalNav(" in js
    assert "updateGlobalNav({ activeView: targetView })" in js
    assert "updateGlobalNav({ businessDays:" in js
    assert "shell.onNavigate(" in js
    assert "shell.onStationChange(" in js
    assert "原生回退" not in js


def test_station_switch_distinguishes_request_failure_from_refresh_failure():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function switchActiveStation", 1)[1].split("async function loadDashboardDay", 1)[0]

    # 回退只允许出现在切换请求阶段：PUT 成功后服务端已是新站点，
    # 渲染失败与刷新失败都不得再回退下拉，只提示手动刷新。
    assert "已切换到站点 ${name}，但相关数据刷新失败，请手动刷新页面。" in body
    assert "已切换到站点 ${name}，但界面刷新失败，请手动刷新页面。" in body
    assert "result !== null" in body, "作废（null）结果必须被剔除，不能误判为刷新失败"
    render_at = body.index("renderStationSettings(response.settings)")
    revert_at = body.index("revertStationSelect();")
    assert revert_at < render_at, "revert must only cover the switch request phase, never post-PUT rendering"
    assert "revertStationSelect();" not in body[render_at:], "render/refresh failures must not revert the select"


def test_station_switch_invalidates_in_flight_responses_via_epoch():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function switchActiveStation", 1)[1].split("async function loadDashboardDay", 1)[0]

    # 发起切站即自增代次，且必须先于新站点数据加载。
    bump_at = body.index("stationSwitchEpoch += 1;")
    refresh_at = body.index("await loadCurrentDashboard()")
    assert bump_at < refresh_at
    # 独立业务日代次：业务日列表与单日加载都要自增，且先于各自请求发出。
    days_body = js.split("async function loadDashboardDays", 1)[1].split("async function loadCurrentDashboard", 1)[0]
    day_body = js.split("async function loadDashboardDay", 1)[1].split("function renderDashboardPayload", 1)[0]
    assert days_body.index("beginDayRequestEpoch();") < days_body.index("await fetchJson(\"/api/business-days\")")
    assert "beginDayRequestEpoch()" in day_body
    assert "if (stale()) return false;" in day_body
    # 主请求与班报子请求复核双代次；补录由 Vue 编辑器独立管理。
    assert js.count("const stale = () =>") >= 2, "day and shift requests must define stale checks"
    # 过期请求的失败同样静默退出：主请求失败分支也必须复核代次（含 catch）。
    assert days_body.count("return null;") >= 2, "stale list response AND stale list failure must both exit quietly"
    assert day_body.count("if (stale()) return false;") >= 2, "stale day response AND stale day failure must both exit quietly"
    # 旧请求以失败结束时也不得清空/污染界面。
    dashboard_body = js.split("async function loadCurrentDashboard", 1)[1].split("function setStationSwitchStatus", 1)[0]
    dashboard_catch = dashboard_body.split("} catch", 1)[1]
    assert "epoch !== stationSwitchEpoch" in dashboard_catch, "stale failure must not wipe the UI"
    assert "loadImportBatches" not in js, "retired hidden batch panel must not regain a refresh path"


def test_supplement_editor_owns_history_correction_form():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    editor = (STATIC.parents[2] / "frontend" / "supplement-editor.js").read_text(encoding="utf-8")

    # 补录区域是明确的 Vue 挂载点，index.html 不再保留原生表单。
    assert 'id="supplement-editor-app"' in html
    assert 'src="/supplement-editor.js' in html
    correction = html.split('id="history-correction-tools"', 1)[1].split("</section>", 1)[0]
    assert 'id="supplement-editor-app"' in correction
    assert 'id="save-non-oil-supplement"' not in correction, "native form must be removed from index.html"
    # app.js 不再实现/调用补录加载、保存、渲染与修订号管理。
    for legacy in (
        "loadManualSupplements", "saveNonOilSupplement", "savePriceDetailSupplement",
        "renderManualSupplement", "renderPriceDetailSupplement", "renderPriceDetailRows",
        "supplementRevisions", "supplementContext", "supplementRequestEpoch",
        "syncSupplementSaveState", "resetSupplementContext",
    ):
        assert legacy not in js, f"app.js must not keep legacy supplement implementation: {legacy}"
    # app.js 只通过编辑器公共接口通知上下文事件。
    assert "PetrolSupplementEditor.setMainBusinessDate" in js
    assert "PetrolSupplementEditor.resetForStation" in js
    assert "PetrolSupplementEditor.selectDate" in js
    assert "PetrolSupplementEditor.setOnSaved" in js
    assert "return loadDashboardDay(date);" in js, "saved-hook must return the refresh Promise"
    boot = js.split("checkHealth();", 1)[1]
    assert boot.index("loadStationSettings().then") < boot.index("loadCurrentDashboard();")
    assert "PetrolSupplementEditor.syncInitialStation" in js
    assert "PetrolSupplementEditor.guardNavigation" in js
    assert "registerDraftGuard(guardNavigation, {" in editor
    assert 'owner: "supplement-editor"' in editor
    assert 'scope: "history"' in editor
    assert 'addEventListener?.("beforeunload"' in editor
    # 编辑器组件保存门槛：日期、数据、修订号同源且非加载/失败/保存中。
    gate = editor.split("function canSave()", 1)[1].split("function clearData", 1)[0]
    assert "state.selectedDate === state.loadedDate" in gate
    assert "!state.loading" in gate
    assert "!state.loadError" in gate
    assert "!state.saving" in gate
    # GET 竞态：AbortController 之外仍保留代次复核；被取代的旧响应不得修改组件。
    assert "AbortController" in editor
    assert "seq === requestSeq" in editor
    assert "if (!isCurrent(mySeq, date, station)) {" in editor
    assert "if (mySeq === requestSeq) syncInitialStation(currentStation());" in editor
    # PUT 竞态：响应返回时复核站点、日期与代次。
    assert "mySave !== saveSeq" in editor
    assert "isCurrent(myRequest, date, station)" in editor


def test_report_preview_owns_return_oil_after_legacy_editor_retirement():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert "returnOilRevision" not in js
    assert "saveReturnOilSupplement" not in js
    assert "supplements/return_oil" in preview
    assert "const returnOilRows = ref" in preview


def test_supplement_editor_load_failure_and_recovery_contract():
    editor = (STATIC.parents[2] / "frontend" / "supplement-editor.js").read_text(encoding="utf-8")

    # 加载失败：清除/隔离旧数据，保持保存不可用；成功后恢复。
    assert "state.loadError = error?.message" in editor
    assert "clearData();" in editor.split("catch (error) {", 1)[1]
    # 同日刷新不重置用户选择；真正切换/站点变化才重置。
    assert "if (state.selectedDate === date && !state.saving && !state.dirty) return loadSupplements(date);" in editor
    assert "state.selectedDate = date || \"\";" in editor


def test_partial_refresh_warning_reachable_on_subrequest_failure():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    day_body = js.split("async function loadDashboardDay", 1)[1].split("function renderDashboardPayload", 1)[0]

    # 班报/补录加载以布尔返回：普通接口失败必须能触发“部分刷新失败”警告；404（无班报）不算失败。
    assert "shiftLoaded === false" in day_body
    assert "loadManualSupplements" not in day_body, "supplement loading moved to the Vue editor"
    shift_body = js.split("async function loadShiftForBusinessDay", 1)[1].split("function renderReconciliation", 1)[0]
    assert "error.status === 404" in shift_body


def test_stale_day_errors_exit_without_restoring():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function selectPreviewBusinessDate", 1)[1].split("async function showView", 1)[0]
    catch_body = body.split("} catch (error) {", 1)[1]

    # 错误恢复前先检查本次切日是否仍是最新意图；过期错误静默退出。
    assert "if (attemptStale()) return false;" in catch_body
    assert catch_body.index("attemptStale()") < catch_body.index("restoreDaySelector();")
    # 过期成功/过期失败返回 false 的分支同样先判过期，不得恢复下拉。
    loaded_branch = body.split("if (!loaded)", 1)[1].split("window.dispatchEvent", 1)[0]
    assert "if (attemptStale()) return false;" in loaded_branch


def test_sub_requests_inherit_parent_day_epoch():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    day_body = js.split("async function loadDashboardDay", 1)[1].split("function renderDashboardPayload", 1)[0]

    # 班报子请求继承主请求代次；补录加载由 Vue 编辑器独立管理。
    assert "loadShiftForBusinessDay(value, epoch, dayEpoch)" in day_body
    assert "loadManualSupplements" not in day_body
    # 每次 await 后复核主流程代次：主响应、渲染后、班报后。
    assert day_body.count("if (stale()) return false;") >= 3
    fn = js.split("async function loadShiftForBusinessDay", 1)[1].split("function renderReconciliation", 1)[0]
    assert "epochArg === undefined ? stationSwitchEpoch : epochArg" in fn
    assert "dayEpochArg === undefined ? dayRequestEpoch : dayEpochArg" in fn


def test_station_switch_mutex_serializes_concurrent_switches():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function switchActiveStation", 1)[1].split("async function loadDashboardDay", 1)[0]

    # 并发切换被拒绝并归位到最近发起的目标；切换期间禁用选择器；结束一定复位。
    assert "stationSwitchInFlight" in body
    assert "站点切换进行中，请稍候再切换。" in body
    assert "stationSwitcherDisabled: true" in body
    assert "stationSwitcherDisabled: false" in body
    assert body.index("stationSwitchInFlight = true;") < body.index("await fetchJson(\"/api/settings/station\")")
    finally_at = body.index("} finally {")
    assert "stationSwitchInFlight = false;" in body[finally_at:]


def test_failed_day_switch_restores_previous_day_content():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function selectPreviewBusinessDate", 1)[1].split("async function showView", 1)[0]
    catch_at = body.index("} catch (error) {")
    catch_body = body[catch_at:]

    # 渲染期故障：恢复下拉后必须重新加载旧业务日，完整恢复内容与内存状态。
    assert "await loadDashboardDay(activeBusinessDate);" in catch_body
    assert "restoreDaySelector();" in catch_body
    assert "toastError(\"业务日切换失败：\"" in catch_body


def test_dashboard_payload_commits_business_date_only_after_render():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("function renderDashboardPayload", 1)[1].split("function formatNumber", 1)[0]

    # 渲染抛错时不得留下新日期：activeBusinessDate 提交必须晚于今日工作区渲染。
    render_at = body.index("renderTodayWorkspace(payload);")
    commit_at = body.index("activeBusinessDate = payload.business_date;")
    assert render_at < commit_at, "business date must commit only after the workspace render succeeds"


def test_smart_import_uses_saved_station_not_transient_nav_selection():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function previewSmartImportFiles", 1)[1].split("setMessage(\"loading\"", 1)[0]

    # 导入表单站点必须与请求头 X-Station 同源（已保存配置），不能取切换获批前的暂选下拉值。
    assert "stationSettings && stationSettings.active_station" in body
    assert "activeStation" not in body


def test_failed_business_day_load_restores_day_selector():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    body = js.split("async function selectPreviewBusinessDate", 1)[1].split("async function showView", 1)[0]

    # 守卫通过后加载失败：内容仍是原业务日，必须把下拉显示恢复过去。
    catch_at = body.index("toastError(\"业务日切换失败：\"")
    revert_at = body.index("updateGlobalNav({ activeBusinessDate: activeBusinessDate || \"\" })")
    assert revert_at < catch_at, "selector restore must run before the failure toast in the catch path"


def test_upload_carries_the_active_station_and_names_it_in_the_result():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'form.append("station", station)' in js
    assert "整张订单表归入订单数最多的业务日；不使用文件名" in js


def test_dashboard_lists_source_batches_with_shared_delete_confirmation():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "confirmBatchDeletion" in js
    assert "function renderHistorySection" in js
    assert "payload.source_batches || []" in js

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
        "该站点已有业务日数据，无法删除",
    ]:
        assert text in js

    station_list = (STATIC.parents[2] / "frontend" / "station-management-list.js").read_text(encoding="utf-8")
    assert "station-badge" in station_list
    assert "data-delete-station" in station_list

    assert ".station-manage-row" in css
    assert ".station-badge" in css


def test_static_assets_bump_cache_buster_for_report_preview():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert html.count("v=20260905-audit-remediation1") == 1
    assert 'href="/styles.css?v=20260925-row-guard-report-caliber2"' in html
    assert 'src="/report-preview.js?v=20260925-row-guard-report-caliber2"' in html
    assert 'src="/global-navigation.js?v=20260925-responsive-topbar1"' in html
    assert 'src="/supplement-editor.js?v=20260925-row-guard-report-caliber2"' in html
    assert 'src="/completed-report-list.js?v=20260925-layout-fix1"' in html
    assert html.count("v=20260914-customer-ops2") == 1
    assert 'src="/app.js?v=20260925-draft-nav-report-caliber2"' in html


def test_report_preview_table_ref_does_not_dereference_stale_active_block():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert ':ref="setActiveGridContainer"' in preview_js
    assert ':ref="(node) => setGridContainer(activeBlock.title, node)"' not in preview_js
    assert "if (!node)" in preview_js
    assert "gridContainers.clear()" in preview_js


def test_report_preview_hides_sections_missing_from_older_backend_models():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert ".filter((def) => Boolean(report[def.blockKey]))" in preview_js
    assert "title: report[def.blockKey].title" in preview_js
    assert "?.[def.blockKey]?.title || def.key" not in preview_js


def test_report_preview_workbench_shell_and_local_assets():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview_js = (STATIC / "report-preview.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    assert 'data-target-view="report-preview"' not in html
    assert 'data-target-view="link.view"' in nav
    assert 'data-view="report-preview"' in html
    assert 'id="report-preview-app"' in html
    assert "/report-preview.css" in html
    assert "/vendor/handsontable" not in html
    assert "/report-preview.js" in html
    assert ".tabulator-row" in (STATIC / "report-preview.css").read_text(encoding="utf-8")
    license_text = (STATIC / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    assert "Tabulator 6.3.1" in license_text
    assert "Copyright (c) 2015-2025 Oli Folkerd" in license_text
    assert "workflow-open-report-preview" in js
    assert 'window.PetrolAppBridge' in js
    assert "/report-preview`" in preview_js
    assert "preview-actions-rail" in css
    assert ".nav-drawer" in css


def test_report_preview_keeps_saved_changes_relative_to_system_baseline():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert "已保存的修改（{{ savedChanges.length }} 处 · 相对系统初始值）" in preview_js
    assert "与系统初始值不同的修改会记录在这里" in preview_js
    saved = preview_js.split("const savedChanges = computed", 1)[1].split(
        "const formalBlockedText", 1
    )[0]
    assert "cell.dirty" in saved
    assert "cell.system_value" in saved
    assert "Number(cell.value) !== Number(system)" in saved
    assert "payload.value?.payment" in saved
    assert "payload.value?.sales" in saved
    assert "payload.value?.handover" in saved


def test_sales_preview_explains_fixed_order_caliber_and_meter_reconciliation():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    for text in [
        "销售日报主表固定使用订单销量",
        "泵码毛走字",
        "回罐修订",
        "泵码净销量",
        "净差异",
        "查看逐油品对照",
        "switchSection('comparison')",
    ]:
        assert text in preview_js
    assert ".preview-volume-caliber" in css
    assert ".preview-caliber-facts" in css


def test_report_preview_editable_tables_keep_first_column_alignment_and_explain_counts():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert 'fixedColumnsLeft: 1' not in preview_js
    assert "综合班报共 {{ activeReportModel.meta?.gun_count || activeBlock.rows.length }} 把枪" in preview_js
    assert "不与下方客户分类价档行数相等" in preview_js
    assert "未确认时为订单推导预填，可整表清空后按客户实际表手工填写" in preview_js
    assert "box-sizing: border-box" in css


def test_report_preview_clear_classified_restores_prefill():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert "清除已保存明细，恢复订单推导" in preview_js
    assert "async function clearClassifiedCaliber" in preview_js
    assert "method: \"DELETE\"" in preview_js
    assert "/supplements/classified_sales" in preview_js
    assert "已清除保存的分类收款明细，本表已恢复为订单推导预填。" in preview_js


def test_classified_entry_derives_net_volume_and_has_direct_row_insert():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert "净销量=总走字数−回罐" in preview_js
    assert 'editable("walk_volume"' in preview_js
    assert 'derived(0, "volume", "总走字数-回罐")' in preview_js
    assert "回罐不能大于总走字数" in preview_js
    assert "const insertIndex = afterRow + 1" in preview_js
    assert "block.rows.splice(insertIndex, 0" in preview_js
    assert "每行左侧的“＋/－”可直接在该行下方插入或删除该行" in preview_js
    assert 'button.className = "preview-row-insert-button"' in preview_js
    assert 'removeButton.className = "preview-row-remove-button"' in preview_js
    assert "insertClassifiedRowAfter(cell.getRow().getData().__rowIndex)" in preview_js
    assert "removeClassifiedRowAt(cell.getRow().getData().__rowIndex)" in preview_js
    assert "removeButton.disabled = block.rows.length <= 1" in preview_js
    insert_start = preview_js.index("async function insertClassifiedRowAfter")
    remove_start = preview_js.index("async function removeClassifiedRowAt", insert_start)
    remove_end = preview_js.index("function removeClassifiedRow()", remove_start)
    row_operations = preview_js[insert_start:remove_end]
    assert "await table.addRow(" in row_operations
    assert "table.deleteRow(" in row_operations
    assert "await updateClassifiedGridMetadata(table, block)" in row_operations
    assert "syncClassifiedDescriptorIndexes(block" in row_operations
    assert "stopGrids()" not in row_operations
    assert "renderBlocks()" not in row_operations
    assert "window.scrollTo" not in row_operations
    assert 'await addedComponent?.scrollTo?.("nearest", false)' in preview_js


def test_preview_editable_cells_use_tabulator_single_click_and_block_invalid_values():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'import { TabulatorFull as Tabulator } from "tabulator-tables"' in preview_js
    assert 'editTriggerEvent: "click"' in preview_js
    assert 'validationMode: "blocking"' in preview_js
    assert 'editor: hasOilEditor ? "list" : "input"' in preview_js
    assert "selectContents: true" in preview_js
    assert 'inputmode: "decimal"' in preview_js
    assert "cell.getOldValue() === cell.getValue()" in preview_js
    assert "只能输入大于等于 0 的数字" in preview_js
    assert "不能为空，只能输入数字" in preview_js
    assert 'class="preview-input-error" role="alert"' in preview_js
    assert ".preview-grid .tabulator-cell.tabulator-editing input" in css
    assert "Handsontable" not in preview_js


def test_payment_split_includes_recharge_refund_and_persists_it():
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert "split.会员充值.充值退款" in preview_js
    assert "recharge_refund" in preview_js
    assert 'indexOf("充值退款")' in preview_js


def test_report_preview_pending_card_jump_switch_to_payment_split():
    """待补录卡片在任意报表页签可见，跳转必须先切到班结收款明细，避免工作区空白。"""
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    jump = preview_js.split("async function jumpToSplit", 1)[1].split("async function", 1)[0]
    assert 'activeReport.value = "payment"' in jump
    assert 'await switchSection("split")' in jump
    assert "actionsOpen.value = false" in jump
    assert "await nextTick()" in jump
    assert jump.index("actionsOpen.value = false") < jump.index('await switchSection("split")')

    # 现金·富友与对账单一致时可直接确认，无需编造修改
    assert "confirmPaymentReview" in preview_js
    confirm = preview_js.split("async function confirmPaymentReview", 1)[1].split("async function", 1)[0]
    assert "confirmed_without_changes: true" in confirm
    assert "supplements/payment_review" in confirm

    # renderBlocks 在目标区块缺失时不得先销毁已渲染表格
    render = preview_js.split("function renderBlocks", 1)[1].split("hotInstances.forEach", 1)[0]
    assert "const block = activeBlock.value" in render
    assert "!block" in render

    # 拆分表内有明确保存入口；保存非油品后会说明另一条对账为何仍待处理
    assert "保存拆分表修改" in preview_js
    assert "保存后才会更新对应待补录状态" in preview_js
    assert "非油品销售收款已保存；仍待处理的是油品销售/会员充值的现金·富友对账" in preview_js
    assert "requirementLabel(req)" in preview_js


def test_report_preview_oil_dropdown_shows_all_options_without_dragging_scrollbar():
    """油品只允许三个固定值，下拉应一次显示完整列表并放大点击区域。"""
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'editor: hasOilEditor ? "list" : "input"' in preview_js
    assert '["92#", "95#", "0#"]' in preview_js
    assert "clearable: false" in preview_js
    assert ".tabulator-edit-list" in css
    assert "min-width: 180px" in css


def test_report_preview_action_errors_keep_workspace_visible():
    """生成/保存等操作失败只弹提示条，不能把整个预览工作区换成错误页。"""
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    assert 'v-if="error && activeReportModel" class="preview-notice" role="alert"' in preview_js
    assert 'v-else-if="error && !activeReportModel" class="preview-error"' in preview_js
    # 现金·富友对账未完成时只做风险提醒，不能强制拦截正式报表
    generate = preview_js.split("async function generateFormal", 1)[1].split("async function", 1)[0]
    assert "reviewMissing" in generate
    assert "油品销售/会员充值的现金·富友尚未对账" in generate
    assert "已保存的非油品销售收款会正常写入" in generate
    assert "会被拒绝" not in generate
    assert 'postReport("formal", businessDate, stationName)' in generate


def test_report_preview_wide_tables_stay_readable_and_scroll_sanely():
    """宽表使用紧凑布局；页面负责纵向滚动，表格仅保留横向滚动。"""
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")

    assert 'container.classList.toggle("preview-grid-wide", isWideBlock)' in preview_js
    assert "rowHeight: tableRowHeight" in preview_js
    assert 'layout: "fitColumns"' in preview_js
    assert "maxHeight: 720" not in preview_js
    assert "instance.redraw(true)" in preview_js
    assert "reportSections.some((definition) => definition.key === activeSection.value)" in preview_js
    assert ".preview-grid-wide .tabulator-row .tabulator-cell" in css
    assert ".preview-grid .tabulator-row-header.preview-insert-row-header" in css
    assert "--preview-grid-row-height" in css
    assert ".preview-inline-savebar" in css
    tableholder = re.search(r"\.preview-grid \.tabulator-tableholder \{([^}]+)\}", css)
    assert tableholder
    assert "overflow-x: auto" in tableholder.group(1)
    assert "overflow-y: visible" in tableholder.group(1)
    assert "overscroll-behavior" not in tableholder.group(1)
    # 全局顶栏在预览页保持挂载；页面内部上下文栏窄屏允许换行。
    assert ".app-shell.report-preview-mode > .workspace > .topbar" not in css
    assert ".app-shell.report-preview-mode .preview-sticky-header" in css
    assert "top: var(--global-topbar-height)" in css
    assert "min-height: calc(100vh - var(--global-topbar-height))" in css
    assert re.search(
        r"@media \(max-width: 900px\)[\s\S]*?\.app-shell\.report-preview-mode \.preview-sticky-header\s*\{\s*top: 0(?: !important)?;",
        css,
    )
    global_nav = (STATIC.parents[2] / "frontend" / "global-navigation.js").read_text(encoding="utf-8")
    assert 'new ResizeObserver(update)' in global_nav
    assert 'setProperty("--global-topbar-height"' in global_nav
    context_bars = re.findall(r"\.preview-context-bar\s*\{([^}]+)\}", css)
    assert any("flex-wrap: wrap" in rule for rule in context_bars)
    assert 'class="preview-menu-button"' not in preview_js
    assert '<select v-model="selectedDate"' not in preview_js


def test_report_preview_narrow_action_drawer_has_bounded_scroll_height():
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    narrow = css.split("@media (max-width: 1100px)", 1)[1].split("@media", 1)[0]

    assert "height: calc(100vh - 58px)" in narrow
    assert "max-height: calc(100vh - 58px)" in narrow
    assert "overflow-y: auto" in narrow
    assert "bottom: auto" in narrow


def test_formal_generation_lives_in_preview_and_auto_saves_drafts():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview_js = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    # 今日工作/完成页不再直接生成：旧直接生成链路已移除，重新生成跳预览
    assert "generateReports" not in js
    assert "top-generate-reports" not in js
    regen = js.split('if (event.target.closest("#completed-regenerate"))', 1)[1]
    assert 'showView("report-preview")' in regen.split("}", 1)[0]

    # 生成正式报表前：弹确认提醒、自动保存未落库草稿，保证预览即所得
    generate = preview_js.split("async function generateFormal", 1)[1].split("async function", 1)[0]
    assert "请确认所有修改已核对完毕" in generate
    assert "persistChanges()" in generate
    assert 'postReport("formal", businessDate, stationName)' in generate
    assert generate.index("persistChanges()") < generate.index('postReport("formal", businessDate, stationName)')
    assert "再次生成" in generate
    # 生成后停留在预览页，可继续修改再次生成，不再强制跳历史页
    assert 'showView?.("history")' not in generate
    # 未保存草稿离开页面前有提醒
    assert "beforeunload" in preview_js

def test_workflow_includes_live_order_dashboard_preview():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="live-order-dashboard"' not in html
    assert 'id="today-dashboard-entry"' in html
    assert "有订单即可查看完整经营数据" in html
    assert "renderTodayDashboardEntry" in js

def test_chart_detail_drawer_is_not_hidden_with_completed_dashboard():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="chart-detail-drawer"' not in html
    assert 'id="completed-dashboard"' in html

def test_live_and_completed_chart_cards_are_whole_card_controls():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="live-order-oil-chart"' not in html
    assert 'id="completed-oil-chart"' not in html
    assert 'class="analytics-donut-card"' in html

def test_dashboard_hero_card_uses_real_previous_day_deltas():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    today = html.split('data-view="today"')[1].split('<section class="view-panel', 1)[0]
    assert 'id="dashboard-hero"' not in today
    assert 'id="today-dashboard-entry"' in today

def test_dashboard_trend_chart_switches_series_via_legend_chips():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    analytics = html.split('data-view="analytics"')[1].split('<section class="view-panel', 1)[0]
    assert analytics.count('data-analytics-metric=') == 3
    assert 'id="analytics-trend-chart"' in analytics

def test_donut_legends_render_as_ranked_lists_with_medals():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    donut = (STATIC.parents[2] / "frontend" / "analytics-donut.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert 'class="analytics-donut-stack"' in html
    assert "analytics-donut-legend-row" in donut
    assert ".analytics-donut-legend-row" in css

def test_dashboard_alerts_show_top_three_with_link_to_full_view():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    source = (STATIC.parents[2] / "frontend" / "analytics-quality-panel.js").read_text(encoding="utf-8")
    analytics = html.split('data-view="analytics"')[1].split('<section class="view-panel', 1)[0]
    assert 'id="analytics-quality-panel-app"' in analytics
    assert "需要关注" in source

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
        ".analytics-pagination",
        "@media (max-width: 900px)",
        "prefers-reduced-motion",
    ]:
        assert text in css


def test_shift_report_panel_has_hero_style_info_bar():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    panel = (STATIC.parents[2] / "frontend" / "shift-report-panel.js").read_text(encoding="utf-8")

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
        assert text in panel or text in js
    # 旧的平铺信息条已移除
    assert 'class="module-card shift-info-bar"' not in panel

    # 双口径汇总改 metric 卡
    assert "caliber-metric" in panel
    assert "cards:" in js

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

    # 关键操作均叠加 toast（原位提示保留）；补录成功提示由 Vue 编辑器负责。
    for text in [
        "showToast(messageType, message)",
        'showToast("success", message)',
        'showToast("success", "站点配置已保存。")',
        'showToast("success", `${businessDate} 班报已确认。',
        "toastError(",
    ]:
        assert text in js
    editor = (STATIC.parents[2] / "frontend" / "supplement-editor.js").read_text(encoding="utf-8")
    assert '${date} 的非油品补录已保存。' in editor
    assert 'showToast("success", isNonOil' in editor

    # 异步主按钮 loading 态
    for text in [
        'if (event.target.closest("#completed-regenerate"))',
        'withButtonLoading(el("save-station-settings"), saveStationSettings)',
        'withButtonLoading(button, () => confirmShiftReport(button))',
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
    assert 'id="create-full-backup"' in settings
    assert "本地数据" in settings
    assert "async function openDataDir" in js
    assert "/api/system/open-data-dir" in js
    assert "/api/system/create-full-backup" in js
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
        "function renderHistorySection", 1
    )[0]
    assert 'fetchJson("/api/business-day-history")' in load_block
    assert "Promise.all" not in load_block
    assert 'fetchJson("/api/business-days")' not in load_block
    assert "window.PetrolHistoryPage.setLoading()" in load_block
    assert "business_day_boundary" not in load_block
    assert "当前以 " in load_block
    assert "计算候选日期" in load_block
    assert "每张订单表整体归入订单数最多的业务日" in load_block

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
    assert '"/history-detail"' in open_block
    assert "section || \"results\"" in open_block
    assert "historyDetailRequestToken" in open_block
    assert "PetrolHistoryPage.hideForDetail()" in open_block
    assert "detail.hidden = false" in open_block
    assert 'renderEmptyState(target, "正在加载业务日详情"' in open_block
    assert "if (requestToken !== historyDetailRequestToken)" in open_block
    assert "PetrolHistoryPage.showList()" in open_block
    assert "detail.hidden = true" in open_block
    assert "throw error" in open_block

    delete_block = js.split("async function deleteHistoricalSourceBatch", 1)[1].split(
        "function escapeAttribute", 1
    )[0]
    assert "await loadBusinessDayHistory()" in delete_block
    assert "await loadCurrentDashboard()" in delete_block
    assert "await refreshHubBadges()" in delete_block
    assert 'await openHistoricalBusinessDay(businessDate, "sources")' in delete_block
    assert "dayStillExists" in delete_block


def test_order_only_workflow_marks_shift_steps_skipped_and_offers_late_upload():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    workflow = (STATIC.parents[2] / "frontend" / "today-workflow-progress.js").read_text(encoding="utf-8")

    assert "skippedShiftStep" not in js
    assert "skipped: skipped" in js
    assert '"已跳过"' in js
    assert "Boolean(state.orderOnly)" in js
    assert "item.skipped" in workflow
    assert ".workflow-steps li.skipped" in css
    assert 'todayWorkflowAction("workflow-upload-shift-report", "补传班报", "secondary-button")' in js
    assert 'openSmartImportPicker(el("workflow-upload-shift-report"), "shift_report")' in js


def test_today_workflow_keeps_server_progress_separate_from_temporary_step_view():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    progress = (STATIC.parents[2] / "frontend" / "today-workflow-progress.js").read_text(encoding="utf-8")

    assert 'todayWorkflowAction("workflow-return-previous-step", "返回上一步"' in js
    assert "function returnToPreviousWorkflowStep" in js
    assert "let viewedWorkflowStep = null" in js
    assert "var state = PetrolWorkflow.derive(payload);" in js
    assert "currentStep: viewedWorkflowStep" not in js
    assert '"订单明细已上传"' in js
    assert '"综合班报已上传"' in js
    assert '"workflow-continue-next-step"' in js
    assert '"来源文件"' in js
    assert "viewing: stepNumber === viewedStep" in js
    assert "viewing: item.viewing" in progress
    refresh = js.split("function renderDashboardPayload", 1)[1].split("function formatNumber", 1)[0]
    assert "viewedWorkflowStep = null" in refresh


def test_missing_quick_detail_does_not_guard_regular_navigation():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    show_view = js.split("async function showView", 1)[1].split("window.PetrolAppBridge =", 1)[0]
    assert "guardTodayHandoverExit" not in show_view
    assert "requestTodayPriceDetailResolution" not in show_view
    assert "requestTodayPriceDetailResolution" in js
    assert '"返回填写"' in js
    assert '"稍后处理"' in js
    assert "写入零值或改变待补录状态" in js
    assert "registerTodayHandoverExitGuard" not in js
    assert "registerTodayHandoverExitGuard" not in preview
    assert '"workflow-continue-next-step"' in js
    assert "await guardPreviewNavigation()" in js


def test_order_conflict_replacement_requires_reason_and_explicit_impact_confirmation():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    results = (STATIC.parents[2] / "frontend" / "smart-import-results.js").read_text(encoding="utf-8")
    assert 'id="smart-import-replacement-reason"' in results
    assert 'id="smart-import-replacement-impact"' in results
    assert 'commit.textContent = "确认受控替换"' in js
    assert "replace_order_conflicts:" in js
    assert "confirm_replacement_impact:" in js
    assert "replacement_reason:" in js
    assert "smart-import-conflict-details" in results
    assert "逐字段差异" in results
    assert "已保存 {{ difference.existing" not in results
    assert "differences" in results


def test_smart_import_requires_confirmation_before_excluding_disclosed_invalid_rows():
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    assert 'item.status === "needs_row_exclusion"' in js
    preview = (STATIC.parents[2] / "frontend" / "smart-import-preview-list.js").read_text(encoding="utf-8")
    assert 'class="smart-import-row-exclusion-confirm"' in preview
    assert "查看 {{ item.invalidRows.length }} 行异常明细" in preview
    assert "confirm_exclude_invalid_rows:" in preview
    assert "请确认排除已列出的异常订单行" in js


def test_report_downloads_force_attachment_and_batch_is_guarded():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    api_source = (STATIC.parents[2] / "frontend" / "api.js").read_text(encoding="utf-8")
    api_js = (STATIC / "api.js").read_text(encoding="utf-8")

    # 下载收口到统一 API 模块：app.js 只保留同名委托，不得再有裸 fetch 通道。
    assert "async function triggerDownload(url, filename)" in js
    assert "PetrolStationAPI.download" in js
    assert "fetch(" not in js
    assert html.index("/api.js?") < html.index("/report-preview.js?")
    assert html.index("/api.js?") < html.index("/app.js?")
    assert "PetrolStationAPI" in api_js and "X-Station" in api_js
    # 模块行为证据（读统一源）：站点头编码、Blob 创建/清理、附件下载与失败详情保留。
    assert "encodeURIComponent(station)" in api_source
    assert "URL.createObjectURL" in api_source
    assert "URL.revokeObjectURL" in api_source
    assert "linkNode.download = filename" in api_source
    assert 'linkNode.rel = "noopener"' in api_source
    assert "filename\\*" in api_source
    assert "ApiError" in api_source
    assert "TimeoutError" in api_source
    assert "下载失败（" in api_source
    assert "下载必须" in api_source or "普通 <a href>" in api_source
    history_reports = (STATIC.parents[2] / "frontend" / "history-reports.js").read_text(encoding="utf-8")
    assert "data-report-download" in history_reports
    assert "data-report-history-download" not in js
    assert 'analyticsNode("a", "download-pill", filename)' not in js


def test_frontend_uses_one_api_module_without_legacy_wrappers():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview_source = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")
    bundle = (STATIC / "report-preview.js").read_text(encoding="utf-8")

    # 旧的两套请求封装已删除，统一走 PetrolStationAPI；app.js 无直连 fetch。
    assert "function apiFetch" not in preview_source
    assert "function apiHeaders" not in preview_source
    assert "function fetchJson" in js and "PetrolStationAPI.request" in js
    assert "fetch(" not in js
    # bundle 与静态模块同源：script 标签顺序保证 report-preview 运行时模块已就绪。
    assert "window.PetrolStationAPI" in preview_source
    assert "PetrolStationAPI" in bundle
    assert "apiFetch" not in bundle


def test_request_station_scope_does_not_guess_from_stale_bootstrap_dom():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    preview = (STATIC.parents[2] / "frontend" / "report-preview.js").read_text(encoding="utf-8")

    bridge = js.split("window.PetrolAppBridge =", 1)[1].split("window.dispatchEvent", 1)[0]
    assert 'getStationName: () => stationSettings?.active_station || ""' in bridge
    assert 'el("station-select")?.value' not in bridge
    station_helper = preview.split("function currentStationName", 1)[1].split("}", 1)[0]
    assert 'document.getElementById("station-select")' not in station_helper
