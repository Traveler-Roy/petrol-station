var PetrolAnalyticsQualityPanelBundle = (() => {
  // frontend/analytics-quality-panel.js
  var { createApp } = window.PetrolVue || {};
  var AnalyticsQualityPanel = {
    data() {
      return { mode: "loading", model: null, message: "" };
    },
    methods: {
      render(model) {
        this.model = model || {};
        this.mode = "ready";
        this.message = "";
      },
      setLoading() {
        this.mode = "loading";
        this.message = "";
      },
      setError(message) {
        this.mode = "error";
        this.message = message || "\u8BF7\u7A0D\u540E\u91CD\u8BD5";
      }
    },
    template: `
    <aside class="analytics-attention-panel" aria-labelledby="analytics-attention-title"><div class="analytics-section-heading"><div><span class="analytics-eyebrow">\u6570\u636E\u72B6\u6001</span><h2 id="analytics-attention-title">\u9700\u8981\u5173\u6CE8</h2></div></div><div v-if="mode === 'ready'" class="analytics-attention-facts"><div v-for="item in model.attentionItems" :key="item.label" class="analytics-attention-row" :class="{ warning: item.warning }"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></div><div v-else class="analytics-attention-facts empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : '\u7ECF\u8425\u5206\u6790\u52A0\u8F7D\u5931\u8D25' }}</strong><span>{{ mode === 'loading' ? '' : message }}</span><button v-if="mode === 'error'" type="button" class="secondary-button" data-analytics-retry="overview">\u91CD\u8BD5</button></div></aside>
    <section class="analytics-data-scope-card"><div class="analytics-section-heading"><div><span class="analytics-eyebrow">\u7EDF\u8BA1\u8BF4\u660E</span><h2>\u6570\u636E\u8303\u56F4</h2></div></div><p class="analytics-scope-note">\u6709\u8BA2\u5355\u7684\u4E1A\u52A1\u65E5\u4F1A\u76F4\u63A5\u7EB3\u5165\u7ECF\u8425\u5206\u6790\uFF1B\u201C\u672A\u786E\u8BA4\u201D\u53EA\u8868\u793A\u73ED\u62A5\u5DE5\u4F5C\u6D41\u72B6\u6001\uFF0C\u4E0D\u5F71\u54CD\u672C\u9875\u7EDF\u8BA1\u3002</p><div v-if="mode === 'ready' && model.hasData" class="analytics-quality-bar"><div v-for="item in model.qualityItems" :key="item.label" class="analytics-quality-item"><span class="analytics-quality-label">{{ item.label }}</span><strong>{{ item.value }}</strong></div><p v-if="model.missingDates" class="analytics-quality-missing">\u8FD1\u671F\u7F3A\u5931\u65E5\u671F\uFF1A{{ model.missingDates }}</p><p v-if="model.sampleWarning" class="analytics-sample-warning">\u5C11\u4E8E 14 \u4E2A\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5\uFF0C\u6682\u4E0D\u8BA1\u7B97\u533A\u95F4\u73AF\u6BD4\u548C\u6D41\u5931\u5BA2\u6237\u3002</p></div><div v-else class="analytics-quality-bar empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u7ECF\u8425\u5206\u6790\u52A0\u8F7D\u5931\u8D25' : '\u6682\u65E0\u8BA2\u5355\u4E1A\u52A1\u65E5') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '\u5BFC\u5165\u8BA2\u5355\u660E\u7EC6\u540E\u751F\u6210\u7ECF\u8425\u5206\u6790\u3002') }}</span></div></section>
  `
  };
  var mounted = false;
  var app = null;
  function mountAnalyticsQualityPanel() {
    const mount = document.getElementById("analytics-quality-panel-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(AnalyticsQualityPanel).mount(mount);
    mounted = true;
  }
  window.PetrolAnalyticsQualityPanel = { render(model) {
    mountAnalyticsQualityPanel();
    if (app) app.render(model);
  }, setLoading() {
    mountAnalyticsQualityPanel();
    if (app) app.setLoading();
  }, setError(message) {
    mountAnalyticsQualityPanel();
    if (app) app.setError(message);
  } };
  mountAnalyticsQualityPanel();
})();
