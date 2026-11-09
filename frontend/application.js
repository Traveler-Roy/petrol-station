import { workbenchRoute } from './sales-workbench-route.js';
import { historyProtection, monitorProtection } from './history-protection.js';
import { nextTick, watch } from "vue";
import { navigation, installNavigation, requestedView } from "./navigation.js";
import { shellState, el, toastError, openGlobalNav, beginTodayWorkflowAction, guardPreviewNavigation, registerDraftGuard, requestTodayPriceDetailResolution, askUnsavedPreview, selectPreviewBusinessDate, showView, checkHealth, bindEvents } from "./controllers/shell.js";
import { settingsState, loadStationSettings, loadOperationLogs } from "./controllers/settings.js";
import { todayState, loadCurrentDashboard, loadDashboardDay, renderShiftReportPanel, renderTodayWorkspace } from "./controllers/today.js";
import { PetrolAppBridge } from "./app-context.js";
import { PetrolSupplementEditor } from "./supplement-editor.js";
import { notify as showToast } from "./notifications.js";
import { loadAnalyticsDashboard } from "./controllers/analysis.js";

// Child components must publish their DOM before controller event adapters bind.
// This also lets page templates retire native placeholder forms entirely.
async function initializeControllers() {
  await nextTick();
Object.assign(PetrolAppBridge, {
  getBusinessDate: () => shellState.activeBusinessDate,
  // 初始化完成前不从静态 DOM 猜站点；省略请求头后由服务端当前配置安全读取。
  getStationName: () => settingsState.stationSettings?.active_station || "",
  refreshBusinessDay: (day, options) => loadDashboardDay(day, undefined, options),
  openNav: openGlobalNav,
  registerDraftGuard,
  requestTodayPriceDetailResolution,
  beginTodayWorkflowAction,
  askUnsaved: askUnsavedPreview,
  selectBusinessDate: selectPreviewBusinessDate,
  showView,
  openSalesWorkbench: async ({target='sales',fromReport=false}={}) => {
    const previous={...workbenchRoute};
    Object.assign(workbenchRoute,{target,returnView:navigation.view==='report-preview'?'report-preview':'today',returnStep:fromReport?5:4});
    if(await showView('sales-workbench')===false)Object.assign(workbenchRoute,previous);
  },
  returnFromSalesWorkbench: async () => {
    const {returnView,returnStep}=workbenchRoute;
    if(await showView(returnView)===false)return;
    if(returnView==='today'){todayState.viewedWorkflowStep=returnStep;renderTodayWorkspace(todayState.latestBusinessDayPayload);}
  },
  openTodayPriceDetail: async () => {
    var currentView = navigation.view;
    if (currentView !== "today" && (await showView("today")) === false) return false;
    var businessDate = shellState.activeBusinessDate || el("business-day-select")?.value || "";
    if (!businessDate) return false;
    var shiftDetail = el("workflow-shift-detail");
    todayState.shiftDetailOpen = true;
    window.dispatchEvent(new CustomEvent("petrol:today-handover-activate", {
      detail: { businessDate, section: "report" },
    }));
    return true;
  },
  closeTodayHandover: async () => {
    if (todayState.handoverClosing) return false;
    todayState.handoverClosing = true;
    const closingStationEpoch = shellState.stationSwitchEpoch;
    const closingDate = shellState.activeBusinessDate;
    try {
      if (!(await guardPreviewNavigation())) return false;
      if (shellState.activeBusinessDate) {
        try { if (!(await loadDashboardDay(closingDate))) return false; }
        catch (error) { toastError("今日工作刷新失败：", error); return false; }
      }
      if (closingStationEpoch !== shellState.stationSwitchEpoch || closingDate !== shellState.activeBusinessDate) return false;
      todayState.shiftDetailOpen = false;
      requestAnimationFrame(() => el("workflow-current-task")?.scrollIntoView({ block: "start", behavior: "smooth" }));
      return true;
    } finally { todayState.handoverClosing = false; }
  },
});

window.dispatchEvent(new CustomEvent("petrol:app-bridge-ready"));

bindEvents();
installNavigation(showView);

renderShiftReportPanel();

if (PetrolSupplementEditor && typeof PetrolSupplementEditor.setOnSaved === "function") {
  PetrolSupplementEditor.setOnSaved((date) => {
    if (date && date === shellState.activeBusinessDate) return loadDashboardDay(date);
    return Promise.resolve();
  });
}




checkHealth();
monitorProtection();
watch(() => [historyProtection.revision, historyProtection.allowed_to], () => renderTodayWorkspace(todayState.latestBusinessDayPayload));
watch(() => shellState.activeBusinessDate, () => {
  if (navigation.view === 'analytics') loadAnalyticsDashboard();
});

loadStationSettings().then((ready) => {
  if (!ready) {
    showToast("error", "站点配置读取失败，请刷新页面重试。业务数据尚未加载。");
    return;
  }
  loadCurrentDashboard().then(() => showView(requestedView()));
  loadOperationLogs();

});

}

initializeControllers().catch((error) => toastError("界面初始化失败：", error));
