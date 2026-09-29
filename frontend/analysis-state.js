import { reactive } from "vue";
import { PetrolAnalyticsUI } from "./analytics-ui.js";
export const analysisActions = {};
export const analyticsV2 = reactive(PetrolAnalyticsUI.createState());
export const analysisState = reactive({
  analyticsCustomersPayload: null, analyticsSearchTimer: null,
  analyticsActiveMetric: "paid_amount", analyticsMonthlyMetric: "paid_amount",
  analyticsDashboardTab: "today", analyticsOverviewPayload: null,
  analyticsSelectedTrendDate: "", analyticsSelectedMonth: "", trendExpanded: false,
  oilTotal: "—", paymentTotal: "—", structureDate: "—", scopeText: "分析范围：正在读取", scopeStatus: "正在加载", scopeWarning: false,
  sampleNote: "", customersStatus: "正在加载…", actionGoal: "", actionNote: "", actionRule: "", platformCount: 0,
  lookupOpen: false, lookupQuery: "", lookupError: "", lookupStatus: "输入客户编号、手机号、卡号或车牌后查询。",
  platformOpen: false, operationOpen: false, operationAction: "", operationTitle: "", operationNoteLabel: "跟进内容", operationNote: "", operationReminder: "", operationBusy: false,
});
