var PetrolAnalyticsTrendDetailsBundle = (() => {
  // frontend/analytics-trend-details.js
  var { createApp } = window.PetrolVue || {};
  var AnalyticsTrendDetails = {
    data() {
      return { mode: "loading", model: null, message: "" };
    },
    methods: {
      render(model) {
        this.model = model || null;
        this.message = "";
        this.mode = "ready";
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
    <div v-if="mode === 'ready' && model && model.summaryItems && model.summaryItems.length" class="analytics-summary-grid">
      <div v-for="item in model.summaryItems" :key="item.label" class="analytics-summary-item"><span class="analytics-summary-label">{{ item.label }}</span><strong>{{ item.value }}</strong></div>
    </div>
    <div v-else class="analytics-summary-grid empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : '\u6682\u65E0\u6570\u636E') }}</strong><span>{{ mode === 'error' ? message : (model && model.summaryNote ? model.summaryNote : '\u8BF7\u5148\u5BFC\u5165\u8BA2\u5355\u660E\u7EC6') }}</span></div>
    <div class="analytics-comparison-heading"><strong>\u533A\u95F4\u5BF9\u6BD4</strong><span>{{ mode === 'ready' && model ? model.comparisonNote : '\u4F7F\u7528\u6240\u6709\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5' }}</span></div>
    <div v-if="mode === 'ready' && model && model.comparisonItems && model.comparisonItems.length" class="analytics-comparison-grid">
      <div v-for="item in model.comparisonItems" :key="item.label" class="analytics-comparison-row"><strong class="analytics-comparison-label">{{ item.label }}</strong><span>\u672C\u671F {{ item.recent }}</span><span>\u524D\u671F {{ item.previous }}</span><span class="analytics-comparison-change" :class="item.changeClass">{{ item.change }}</span></div>
    </div>
    <div v-else class="analytics-comparison-grid empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : ((model && model.comparisonTitle) || '\u6682\u4E0D\u8BA1\u7B97\u533A\u95F4\u5BF9\u6BD4')) }}</strong><span>{{ mode === 'error' ? message : ((model && model.comparisonNote) || '\u81F3\u5C11\u9700\u8981 14 \u4E2A\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5\u3002') }}</span></div>
  `
  };
  var mounted = false;
  var app = null;
  function mountAnalyticsTrendDetails() {
    const mount = document.getElementById("analytics-trend-details-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(AnalyticsTrendDetails).mount(mount);
    mounted = true;
  }
  window.PetrolAnalyticsTrendDetails = {
    render(model) {
      mountAnalyticsTrendDetails();
      if (app) app.render(model);
    },
    setLoading() {
      mountAnalyticsTrendDetails();
      if (app) app.setLoading();
    },
    setError(message) {
      mountAnalyticsTrendDetails();
      if (app) app.setError(message);
    }
  };
  mountAnalyticsTrendDetails();
})();
