import { AnalyticsDonut } from "../analytics-donut.js";
import { AnalyticsTodaySummary } from "../analytics-today-summary.js";
import { AnalyticsTrends } from "../analytics-trends.js";
import { navigation } from "../navigation.js";
import { analysisState, analysisActions } from "../analysis-state.js";
import template from "./analytics.html";

export const AnalyticsView = {
  components: { AnalyticsDonut, AnalyticsTodaySummary, AnalyticsTrends },
  setup: () => ({ navigation, analysis: analysisState, analysisActions }),
  template,
};
