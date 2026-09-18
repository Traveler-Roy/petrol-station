var PetrolAnalyticsRollingBundle = (() => {
  // frontend/analytics-rolling-summary.js
  var { createApp } = window.PetrolVue || {};
  var formatter = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
  function factText(value, unit, compactMoney) {
    const number = Number(value || 0);
    if (!Number.isFinite(number)) return "\u2014";
    if (compactMoney && Math.abs(number) >= 1e4) {
      return `${(number / 1e4).toFixed(number >= 1e5 ? 1 : 2).replace(/\.0+$/, "")} \u4E07\u5143`;
    }
    return `${formatter.format(number)}${unit ? ` ${unit}` : ""}`;
  }
  function changeText(entry) {
    if (!entry || entry.absolute_change === null || entry.absolute_change === void 0) return "\u65E0\u4E0A\u671F\u6570\u636E";
    if (entry.relative_change === null || entry.relative_change === void 0) return "\u8F83\u524D 30 \u65E5 \u2014";
    const percent = Number(entry.relative_change) * 100;
    return `\u8F83\u524D 30 \u65E5 ${percent > 0 ? "+" : ""}${percent.toFixed(1)}%`;
  }
  var AnalyticsRollingSummary = {
    data() {
      return { mode: "loading", payload: null, message: "" };
    },
    computed: {
      summary() {
        return this.payload && this.payload.rolling_30_summary || {};
      },
      comparison() {
        return this.payload && this.payload.rolling_30_comparison || {};
      },
      dates() {
        return this.payload && Array.isArray(this.payload.rolling_30_business_dates) ? this.payload.rolling_30_business_dates : [];
      },
      hasData() {
        return this.dates.length > 0;
      },
      metrics() {
        return [
          ["\u5B9E\u6536\u91D1\u989D", "paid_amount", "\u5143", true],
          ["\u6CB9\u54C1\u9500\u91CF", "volume_liters", "\u5347", false],
          ["\u6CB9\u54C1\u8BA2\u5355", "fuel_order_count", "\u7B14", false]
        ].map(([label, key, unit, compact]) => {
          const comparison = this.comparison[key] || {};
          const relative = Number(comparison.relative_change);
          return {
            label,
            value: factText(this.summary[key], unit, compact),
            change: changeText(comparison),
            changeClass: Number.isFinite(relative) && relative !== 0 ? relative > 0 ? "up" : "down" : ""
          };
        });
      },
      efficiencyMetrics() {
        if (!this.hasData) return [];
        return [
          ["\u5E73\u5747\u5BA2\u5355", factText(this.summary.average_ticket, "\u5143", false)],
          ["\u5E73\u5747\u6BCF\u5355\u5347\u6570", factText(this.summary.average_volume_per_order, "\u5347", false)],
          ["\u65E5\u5747\u5B9E\u6536", factText(Number(this.summary.paid_amount || 0) / this.dates.length, "\u5143", true)],
          ["\u65E5\u5747\u9500\u91CF", factText(Number(this.summary.volume_liters || 0) / this.dates.length, "\u5347", false)]
        ];
      }
    },
    methods: {
      applyPayload(payload) {
        this.payload = payload || {};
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
    <section class="analytics-core-panel" aria-labelledby="analytics-rolling-title">
      <div class="analytics-section-heading"><div><span class="analytics-eyebrow">\u622A\u81F3\u6700\u65B0\u4E1A\u52A1\u65E5</span><h2 id="analytics-rolling-title">\u6700\u8FD1 30 \u65E5\u603B\u89C8</h2></div><span>{{ mode === 'ready' && hasData ? dates.length + ' \u4E2A\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5' : '\u2014' }}</span></div>
      <div v-if="mode === 'ready' && hasData" class="analytics-rolling-kpi-grid">
        <article v-for="metric in metrics" :key="metric.label" class="analytics-rolling-kpi"><span>{{ metric.label }}</span><strong>{{ metric.value }}</strong><small class="analytics-rolling-change" :class="metric.changeClass">{{ metric.change }}</small></article>
      </div>
      <div v-else class="analytics-rolling-kpi-grid empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : '\u6700\u8FD1 30 \u65E5\u6682\u65E0\u6570\u636E') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '\u6709\u8BA2\u5355\u7684\u4E1A\u52A1\u65E5\u4F1A\u663E\u793A\u5728\u8FD9\u91CC') }}</span></div>
      <div v-if="mode === 'ready' && efficiencyMetrics.length" class="analytics-efficiency-grid">
        <div v-for="metric in efficiencyMetrics" :key="metric[0]" class="analytics-efficiency-item"><span>{{ metric[0] }}</span><strong>{{ metric[1] }}</strong></div>
      </div>
      <div v-else class="analytics-efficiency-grid empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : '\u6682\u65E0\u6548\u7387\u6307\u6807') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '\u5F53\u524D\u8303\u56F4\u6CA1\u6709\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5') }}</span></div>
    </section>
  `
  };
  var mounted = false;
  var app = null;
  function mountAnalyticsRollingSummary() {
    const mount = document.getElementById("analytics-rolling-summary-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(AnalyticsRollingSummary).mount(mount);
    mounted = true;
  }
  window.PetrolAnalyticsRolling = {
    render(payload) {
      mountAnalyticsRollingSummary();
      if (app) app.applyPayload(payload);
    },
    setLoading() {
      mountAnalyticsRollingSummary();
      if (app) app.setLoading();
    },
    setError(message) {
      mountAnalyticsRollingSummary();
      if (app) app.setError(message);
    }
  };
  mountAnalyticsRollingSummary();
})();
