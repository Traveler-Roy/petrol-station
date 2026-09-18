const { createApp } = window.PetrolVue || {};

const AnalyticsQualityPanel = {
  data() { return { mode: "loading", model: null, message: "" }; },
  methods: {
    render(model) { this.model = model || {}; this.mode = "ready"; this.message = ""; },
    setLoading() { this.mode = "loading"; this.message = ""; },
    setError(message) { this.mode = "error"; this.message = message || "请稍后重试"; },
  },
  template: `
    <aside class="analytics-attention-panel" aria-labelledby="analytics-attention-title"><div class="analytics-section-heading"><div><span class="analytics-eyebrow">数据状态</span><h2 id="analytics-attention-title">需要关注</h2></div></div><div v-if="mode === 'ready'" class="analytics-attention-facts"><div v-for="item in model.attentionItems" :key="item.label" class="analytics-attention-row" :class="{ warning: item.warning }"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></div><div v-else class="analytics-attention-facts empty-state"><strong>{{ mode === 'loading' ? '正在加载' : '经营分析加载失败' }}</strong><span>{{ mode === 'loading' ? '' : message }}</span><button v-if="mode === 'error'" type="button" class="secondary-button" data-analytics-retry="overview">重试</button></div></aside>
    <section class="analytics-data-scope-card"><div class="analytics-section-heading"><div><span class="analytics-eyebrow">统计说明</span><h2>数据范围</h2></div></div><p class="analytics-scope-note">有订单的业务日会直接纳入经营分析；“未确认”只表示班报工作流状态，不影响本页统计。</p><div v-if="mode === 'ready' && model.hasData" class="analytics-quality-bar"><div v-for="item in model.qualityItems" :key="item.label" class="analytics-quality-item"><span class="analytics-quality-label">{{ item.label }}</span><strong>{{ item.value }}</strong></div><p v-if="model.missingDates" class="analytics-quality-missing">近期缺失日期：{{ model.missingDates }}</p><p v-if="model.sampleWarning" class="analytics-sample-warning">少于 14 个有订单业务日，暂不计算区间环比和流失客户。</p></div><div v-else class="analytics-quality-bar empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '经营分析加载失败' : '暂无订单业务日') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '导入订单明细后生成经营分析。') }}</span></div></section>
  `,
};
let mounted = false;
let app = null;
function mountAnalyticsQualityPanel() { const mount = document.getElementById("analytics-quality-panel-app"); if (!mount || mounted || !createApp) return; app = createApp(AnalyticsQualityPanel).mount(mount); mounted = true; }
window.PetrolAnalyticsQualityPanel = { render(model) { mountAnalyticsQualityPanel(); if (app) app.render(model); }, setLoading() { mountAnalyticsQualityPanel(); if (app) app.setLoading(); }, setError(message) { mountAnalyticsQualityPanel(); if (app) app.setError(message); } };
mountAnalyticsQualityPanel();
