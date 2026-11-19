import { reactive } from "vue";
import { PetrolAnalyticsUI } from "./analytics-ui.js";
export const analysisActions = {};
export const analyticsV2 = reactive(PetrolAnalyticsUI.createState());
export const analysisState = reactive({
  analyticsCustomersPayload: null, analyticsSearchTimer: null,
  overviewError: "", analyticsDashboardTab: "today", analyticsOverviewPayload: null,
  sampleNote: "", actionGoal: "", actionRule: "",
  lookupOpen: false, lookupQuery: "", lookupError: "", lookupStatus: "输入客户编号、手机号、卡号或车牌后查询。",
  platformOpen: false, operationOpen: false, operationAction: "", operationTitle: "", operationNoteLabel: "跟进内容", operationNote: "", operationReminder: "", operationBusy: false,
});
