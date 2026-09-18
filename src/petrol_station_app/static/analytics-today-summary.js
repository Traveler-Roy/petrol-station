var PetrolAnalyticsTodayBundle = (() => {
  // frontend/analytics-today-summary.js
  var { createApp } = window.PetrolVue || {};
  var palette = ["#1677e8", "#1f9d73", "#d99a25"];
  var formatter = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
  function factText(value, unit, compactMoney) {
    const number = Number(value || 0);
    if (!Number.isFinite(number)) return "\u2014";
    if (compactMoney && Math.abs(number) >= 1e4) {
      return `${(number / 1e4).toFixed(number >= 1e5 ? 1 : 2).replace(/\.0+$/, "")} \u4E07\u5143`;
    }
    return `${formatter.format(number)}${unit ? ` ${unit}` : ""}`;
  }
  var AnalyticsTodaySummary = {
    data() {
      return { mode: "loading", payload: null, message: "" };
    },
    computed: {
      quality() {
        return this.payload && this.payload.data_quality || {};
      },
      summary() {
        return this.payload && this.payload.current_day_summary || {};
      },
      hasBusinessDay() {
        return Number(this.quality.confirmed_day_count || 0) > 0;
      },
      currentDate() {
        return this.payload && this.payload.current_business_date || this.quality.cutoff || "\u2014";
      },
      kpis() {
        return [
          ["\u603B\u5B9E\u6536\u91D1\u989D", factText(this.summary.paid_amount, "\u5143", true)],
          ["\u6CB9\u54C1\u9500\u91CF", factText(this.summary.volume_liters, "\u5347", false)],
          ["\u6CB9\u54C1\u8BA2\u5355", factText(this.summary.fuel_order_count, "\u7B14", false)],
          ["\u5145\u503C\u91D1\u989D", factText(this.summary.recharge_amount, "\u5143", true)]
        ];
      },
      efficiencyMetrics() {
        if (!this.hasBusinessDay || !(this.payload && this.payload.current_business_date)) return [];
        return [
          ["\u5E73\u5747\u5BA2\u5355", factText(this.summary.average_ticket, "\u5143", false)],
          ["\u5E73\u5747\u6BCF\u5355\u5347\u6570", factText(this.summary.average_volume_per_order, "\u5347", false)],
          ["\u65E5\u5747\u5B9E\u6536", factText(this.summary.paid_amount, "\u5143", true)],
          ["\u65E5\u5747\u9500\u91CF", factText(this.summary.volume_liters, "\u5347", false)]
        ];
      },
      revenueRows() {
        const rows = [
          ["\u6CB9\u54C1\u5B9E\u6536", Number(this.summary.fuel_paid_amount || 0)],
          ["\u4FBF\u5229\u5E97\u5B9E\u6536", Number(this.summary.store_amount || 0)],
          ["\u5145\u503C\u91D1\u989D", Number(this.summary.recharge_amount || 0)]
        ].filter((row) => row[1] > 0);
        const total = rows.reduce((sum, row) => sum + row[1], 0);
        return rows.map((row, index) => ({
          label: row[0],
          value: row[1],
          share: total ? row[1] / total * 100 : 0,
          color: palette[index % palette.length]
        }));
      },
      revenueTotal() {
        return this.revenueRows.reduce((total, row) => total + row.value, 0);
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
      },
      factText
    },
    template: `
    <section class="analytics-core-panel" aria-labelledby="analytics-current-day-title">
      <div class="analytics-section-heading">
        <div><span class="analytics-eyebrow">\u6700\u65B0\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5</span><h2 id="analytics-current-day-title"><span>{{ mode === 'ready' ? currentDate : '\u2014' }}</span> \u7ECF\u8425\u7ED3\u679C</h2></div>
        <span>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D\u2026' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : (hasBusinessDay ? '\u8BA2\u5355\u6570\u636E' : '\u6682\u65E0\u8BA2\u5355\u4E1A\u52A1\u65E5')) }}</span>
      </div>
      <div v-if="mode === 'ready' && hasBusinessDay" class="analytics-kpi-strip analytics-today-kpi-strip">
        <div v-for="metric in kpis" :key="metric[0]" class="analytics-kpi"><span>{{ metric[0] }}</span><strong>{{ metric[1] }}</strong></div>
      </div>
      <div v-else class="analytics-kpi-strip analytics-today-kpi-strip analytics-kpi-strip-placeholder" aria-hidden="true">
        <div v-for="index in 4" :key="index" class="analytics-kpi"><span>\u2014</span><strong>\u2014</strong></div>
      </div>
      <div v-if="mode === 'ready' && efficiencyMetrics.length" class="analytics-efficiency-grid">
        <div v-for="metric in efficiencyMetrics" :key="metric[0]" class="analytics-efficiency-item"><span>{{ metric[0] }}</span><strong>{{ metric[1] }}</strong></div>
      </div>
      <div v-else class="analytics-efficiency-grid empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : '\u6682\u65E0\u6548\u7387\u6307\u6807') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '\u5F53\u524D\u8303\u56F4\u6CA1\u6709\u6709\u8BA2\u5355\u4E1A\u52A1\u65E5') }}</span></div>
    </section>
    <section class="analytics-revenue-card" aria-labelledby="analytics-revenue-title">
      <div class="analytics-section-heading"><div><span class="analytics-eyebrow">\u5F53\u65E5\u6536\u5165</span><h2 id="analytics-revenue-title">\u6536\u5165\u6784\u6210</h2></div><strong>{{ mode === 'ready' && revenueTotal ? factText(revenueTotal, '\u5143', false) : '\u2014' }}</strong></div>
      <div v-if="mode === 'ready' && revenueRows.length" class="analytics-revenue-mix">
        <div class="analytics-revenue-track" role="img" :aria-label="'\u5F53\u65E5\u6536\u5165\u6784\u6210\uFF0C\u603B\u8BA1 ' + factText(revenueTotal, '\u5143', false)">
          <span v-for="row in revenueRows" :key="row.label" class="analytics-revenue-segment" :style="{ width: row.share + '%', backgroundColor: row.color }" :title="row.label + ' ' + factText(row.value, '\u5143', false)"></span>
        </div>
        <div class="analytics-revenue-legend">
          <div v-for="row in revenueRows" :key="row.label" class="analytics-revenue-legend-item"><i class="analytics-donut-dot" :style="{ backgroundColor: row.color }"></i><span>{{ row.label }}</span><strong>{{ factText(row.value, '\u5143', false) }}</strong><b>{{ row.share.toFixed(1) }}%</b></div>
        </div>
      </div>
      <div v-else class="analytics-revenue-mix empty-state"><strong>{{ mode === 'loading' ? '\u6B63\u5728\u52A0\u8F7D' : (mode === 'error' ? '\u52A0\u8F7D\u5931\u8D25' : '\u6682\u65E0\u6536\u5165\u6784\u6210') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '\u5F53\u524D\u4E1A\u52A1\u65E5\u6CA1\u6709\u53EF\u5C55\u793A\u7684\u91D1\u989D') }}</span></div>
    </section>
  `
  };
  var mounted = false;
  var app = null;
  function mountAnalyticsTodaySummary() {
    const mount = document.getElementById("analytics-today-summary-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(AnalyticsTodaySummary).mount(mount);
    mounted = true;
  }
  window.PetrolAnalyticsToday = {
    render(payload) {
      mountAnalyticsTodaySummary();
      if (app) app.applyPayload(payload);
    },
    setLoading() {
      mountAnalyticsTodaySummary();
      if (app) app.setLoading();
    },
    setError(message) {
      mountAnalyticsTodaySummary();
      if (app) app.setError(message);
    }
  };
  mountAnalyticsTodaySummary();
})();
