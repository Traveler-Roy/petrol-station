
import { reactive } from "vue";
const panelState = reactive({ mode: "loading", payload: null, message: "" });

const formatter = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });

function factText(value, unit, compactMoney) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (compactMoney && Math.abs(number) >= 10000) {
    return `${(number / 10000).toFixed(number >= 100000 ? 1 : 2).replace(/\.0+$/, "")} 万元`;
  }
  return `${formatter.format(number)}${unit ? ` ${unit}` : ""}`;
}

function changeText(entry) {
  if (entry?.status === 'new') return '较前 30 日 新增';
  if (!entry || entry.absolute_change === null || entry.absolute_change === undefined) return "无上期数据";
  if (entry.relative_change === null || entry.relative_change === undefined) return "较前 30 日 —";
  const percent = Number(entry.relative_change) * 100;
  return `较前 30 日 ${percent > 0 ? "+" : ""}${percent.toFixed(1)}%`;
}

export const AnalyticsRollingSummary = {
  data: () => panelState,
  computed: {
    summary() {
      return (this.payload && this.payload.rolling_30_summary) || {};
    },
    comparison() {
      return (this.payload && this.payload.rolling_30_comparison) || {};
    },
    dates() {
      return (this.payload && Array.isArray(this.payload.rolling_30_business_dates)) ? this.payload.rolling_30_business_dates : [];
    },
    hasData() {
      return this.dates.length > 0 || Object.keys(this.summary.completeness?.sources || {}).length > 0;
    },
    metrics() {
      return [
        ["销售结算", "paid_amount", "元", true],
        ["油品销量", "volume_liters", "升", false],
        ["油品订单", "fuel_order_count", "笔", false],
      ].map(([label, key, unit, compact]) => {
        const comparison = this.comparison[key] || {};
        const relative = Number(comparison.relative_change);
        return {
          label,
          value: factText(this.summary[key], unit, compact),
          change: changeText(comparison),
          changeClass: Number.isFinite(relative) && relative !== 0 ? (relative > 0 ? "up" : "down") : "",
        };
      });
    },
    efficiencyMetrics() {
      if (!this.hasData) return [];
      return [
        ["平均客单", factText(this.summary.average_ticket, "元", false)],
        ["平均每单升数", factText(this.summary.average_volume_per_order, "升", false)],
        ["日均销售结算（有值日）", factText(this.summary.average_paid_per_business_day, "元", true)],
        ["日均销量（有值日）", factText(this.summary.average_volume_per_business_day, "升", false)],
      ];
    },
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
      this.message = message || "请稍后重试";
    },
  },
  template: `
    <section class="analytics-core-panel" aria-labelledby="analytics-rolling-title">
      <div class="analytics-section-heading"><div><span class="analytics-eyebrow">{{ payload?.selected_business_date ? '截至所选业务日' : '截至最新业务日' }}</span><h2 id="analytics-rolling-title">最近 30 日总览</h2></div><span>{{ mode === 'ready' && hasData ? dates.length + ' 个有订单业务日' : '—' }}</span></div>
      <div v-if="mode === 'ready' && hasData" class="analytics-rolling-kpi-grid">
        <article v-for="metric in metrics" :key="metric.label" class="analytics-rolling-kpi"><span>{{ metric.label }}</span><strong>{{ metric.value }}</strong><small class="analytics-rolling-change" :class="metric.changeClass">{{ metric.change }}</small></article>
      </div>
      <div v-else class="analytics-rolling-kpi-grid empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '加载失败' : '最近 30 日暂无数据') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '有订单的业务日会显示在这里') }}</span></div>
      <p v-if="mode === 'ready' && summary.completeness?.complete === false" class="analytics-quality-missing">区间不完整：缺 {{ summary.completeness.missing_days.length }} 日，{{ summary.completeness.unconfirmed_days.length }} 日确认资料待补<span v-if="summary.completeness.accepted_volume_difference_days?.length">，{{ summary.completeness.accepted_volume_difference_days.length }} 日已接受出表销量差额</span>。</p>
      <div v-if="mode === 'ready' && efficiencyMetrics.length" class="analytics-efficiency-grid">
        <div v-for="metric in efficiencyMetrics" :key="metric[0]" class="analytics-efficiency-item"><span>{{ metric[0] }}</span><strong>{{ metric[1] }}</strong></div>
      </div>
      <div v-else class="analytics-efficiency-grid empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '加载失败' : '暂无效率指标') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '当前范围没有有订单业务日') }}</span></div>
    </section>
  `,
};
export const PetrolAnalyticsRolling = { render: function(payload) {
      panelState.payload = payload || {};
      panelState.message = "";
      panelState.mode = "ready";
    },
setLoading: function() {
      panelState.mode = "loading";
      panelState.message = "";
    },
setError: function(message) {
      panelState.mode = "error";
      panelState.message = message || "请稍后重试";
    } };
