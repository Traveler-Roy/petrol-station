import { navigation } from "./navigation.js";
import { createApp, h, Fragment } from "vue";
import { DecisionDialogs } from "./decision-dialog.js";
import { TodayView } from "./pages/today.js";
import { ReportPreviewView } from "./pages/report-preview.js";
import { AnalyticsView } from "./pages/analytics.js";
import { CustomerAnalysisView } from "./pages/customer-analysis.js";
import { HistoryView } from "./pages/history.js";
import { SettingsView } from "./pages/settings.js";
import { HelpView } from "./pages/help.js";
import { GlobalDrawer } from "./global-navigation.js";
import { SmartImportPreviewList } from "./smart-import-preview-list.js";
import { SmartImportResults } from "./smart-import-results.js";
import { TopBar } from "./global-navigation.js";
import { state as nav } from "./global-navigation.js";
import { runAction } from "./ui-actions.js";
import { actionBusy } from "./ui-actions.js";
import { importsState } from "./imports-state.js";
import { importsActions } from "./imports-state.js";
import { settingsState } from "./settings-state.js";
import shellTemplate from "./shell.html";
const Shell = { components: { AnalyticsView, CustomerAnalysisView, GlobalDrawer, HelpView, HistoryView, ReportPreviewView, SettingsView, SmartImportPreviewList, SmartImportResults, TodayView, TopBar }, setup: () => ({ navigation, nav, runAction, actionBusy, imports: importsState, importsActions, settings: settingsState }), template: shellTemplate };
let application;
export function startApplication() {
  if (application) return application;
  application = createApp({ name: "PetrolStationApplication", render: () => h(Fragment, [h(Shell), h(DecisionDialogs)]) });
  application.mount("#app");
  return application;
}
