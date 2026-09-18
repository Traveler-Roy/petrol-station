const { createApp } = window.PetrolVue || {};

const AnalyticsTrendDetails = {
  data() { return { mode: "loading", model: null, message: "" }; },
  methods: {
    render(model) { this.model = model || null; this.message = ""; this.mode = "ready"; },
    setLoading() { this.mode = "loading"; this.message = ""; },
    setError(message) { this.mode = "error"; this.message = message || "请稍后重试"; },
  },
  template: `
    <div v-if="mode === 'ready' && model && model.summaryItems && model.summaryItems.length" class="analytics-summary-grid">
      <div v-for="item in model.summaryItems" :key="item.label" class="analytics-summary-item"><span class="analytics-summary-label">{{ item.label }}</span><strong>{{ item.value }}</strong></div>
    </div>
    <div v-else class="analytics-summary-grid empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '加载失败' : '暂无数据') }}</strong><span>{{ mode === 'error' ? message : (model && model.summaryNote ? model.summaryNote : '请先导入订单明细') }}</span></div>
    <div class="analytics-comparison-heading"><strong>区间对比</strong><span>{{ mode === 'ready' && model ? model.comparisonNote : '使用所有有订单业务日' }}</span></div>
    <div v-if="mode === 'ready' && model && model.comparisonItems && model.comparisonItems.length" class="analytics-comparison-grid">
      <div v-for="item in model.comparisonItems" :key="item.label" class="analytics-comparison-row"><strong class="analytics-comparison-label">{{ item.label }}</strong><span>本期 {{ item.recent }}</span><span>前期 {{ item.previous }}</span><span class="analytics-comparison-change" :class="item.changeClass">{{ item.change }}</span></div>
    </div>
    <div v-else class="analytics-comparison-grid empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '加载失败' : ((model && model.comparisonTitle) || '暂不计算区间对比')) }}</strong><span>{{ mode === 'error' ? message : ((model && model.comparisonNote) || '至少需要 14 个有订单业务日。') }}</span></div>
  `,
};

let mounted = false;
let app = null;
function mountAnalyticsTrendDetails() {
  const mount = document.getElementById("analytics-trend-details-app");
  if (!mount || mounted || !createApp) return;
  app = createApp(AnalyticsTrendDetails).mount(mount);
  mounted = true;
}
window.PetrolAnalyticsTrendDetails = {
  render(model) { mountAnalyticsTrendDetails(); if (app) app.render(model); },
  setLoading() { mountAnalyticsTrendDetails(); if (app) app.setLoading(); },
  setError(message) { mountAnalyticsTrendDetails(); if (app) app.setError(message); },
};
mountAnalyticsTrendDetails();
