
import { reactive } from "vue";
const panelState = reactive({ mode: "loading", payload: null, message: "" });

const palette = ["#1677e8", "#1f9d73", "#d99a25"];
const formatter = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });

function factText(value, unit, compactMoney) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (unit === '升' && /^-?\d+(?:\.\d+)?$/.test(String(value))) {
    const [integer, fraction] = String(value).split('.');
    const decimals = (fraction || '').replace(/0+$/, '');
    return `${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${decimals ? '.' + decimals : ''} 升`;
  }
  if (compactMoney && Math.abs(number) >= 10000) {
    return `${(number / 10000).toFixed(number >= 100000 ? 1 : 2).replace(/\.0+$/, "")} 万元`;
  }
  return `${formatter.format(number)}${unit ? ` ${unit}` : ""}`;
}

export const AnalyticsTodaySummary = {
  data: () => panelState,
  computed: {
    quality() {
      return (this.payload && this.payload.data_quality) || {};
    },
    summary() {
      return (this.payload && this.payload.current_day_summary) || {};
    },
    hasBusinessDay() {
      if(this.payload?.selected_business_date)return this.payload.current_day_has_orders||Object.values(this.summary.metrics||{}).some(metric=>metric.value!=null);
      return Number(this.quality.confirmed_day_count || 0) > 0;
    },
    currentDate() {
      return (this.payload && this.payload.current_business_date) || this.quality.cutoff || "—";
    },
    kpis() {
      return [
        ["销售结算", factText(this.summary.paid_amount, "元", true)],
        ["油品销量", factText(this.summary.volume_liters, "升", false)],
        ["油品订单", factText(this.summary.fuel_order_count, "笔", false)],
        ["充值本金", factText(this.summary.recharge_amount, "元", true)],
        ["资金净流入", factText(this.summary.net_cash_inflow, "元", true)],
      ];
    },
    efficiencyMetrics() {
      if (!this.hasBusinessDay || !(this.payload && this.payload.current_business_date)) return [];
      return [
        ["平均客单", factText(this.summary.average_ticket, "元", false)],
        ["平均每单升数", factText(this.summary.average_volume_per_order, "升", false)],
        ["日均销售结算", factText(this.summary.paid_amount, "元", true)],
        ["日均销量", factText(this.summary.volume_liters, "升", false)],
      ];
    },
    revenueRows() {
      if (!this.revenueComplete) return [];
      const rows = [
        ["油品销售结算", Number(this.summary.fuel_paid_amount || 0)],
        ["非油品销售结算", Number(this.summary.store_amount || 0)],
        ["充值本金", Number(this.summary.recharge_amount || 0)],
      ].filter((row) => row[1] > 0);
      const total = rows.reduce((sum, row) => sum + row[1], 0);
      return rows.map((row, index) => ({
        label: row[0],
        value: row[1],
        share: total ? row[1] / total * 100 : 0,
        color: palette[index % palette.length],
      }));
    },
    revenueTotal() {
      return this.revenueRows.reduce((total, row) => total + row.value, 0);
    },
    revenueComplete() {
      return ['fuel_paid_amount', 'store_amount', 'recharge_amount'].every(key => this.summary[key] !== null && this.summary[key] !== undefined);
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
    factText,
  },
  template: `
    <section class="analytics-core-panel" aria-labelledby="analytics-current-day-title">
      <div class="analytics-section-heading">
        <div><span class="analytics-eyebrow">{{ payload?.selected_business_date ? '所选业务日' : '最新有订单业务日' }}</span><h2 id="analytics-current-day-title"><span>{{ mode === 'ready' ? currentDate : '—' }}</span> 经营结果</h2></div>
        <span>{{ mode === 'loading' ? '正在加载…' : (mode === 'error' ? '加载失败' : (hasBusinessDay ? (summary.completeness?.complete ? '已核对资料' : '已有资料 · 待核对') : '暂无订单业务日')) }}</span>
      </div>
      <div v-if="mode === 'ready' && hasBusinessDay" class="analytics-kpi-strip analytics-today-kpi-strip">
        <div v-for="metric in kpis" :key="metric[0]" class="analytics-kpi"><span>{{ metric[0] }}</span><strong>{{ metric[1] }}</strong></div>
      </div>
      <div v-else class="analytics-kpi-strip analytics-today-kpi-strip analytics-kpi-strip-placeholder" aria-hidden="true">
        <div v-for="index in 4" :key="index" class="analytics-kpi"><span>—</span><strong>—</strong></div>
      </div>
      <p v-if="mode === 'ready' && summary.completeness?.complete === false" class="analytics-quality-missing">资料尚未完整：以下为已有数据小计／参考值，空白未计入；可继续查看并随时补录。</p>
      <div v-if="mode === 'ready' && efficiencyMetrics.length" class="analytics-efficiency-grid">
        <div v-for="metric in efficiencyMetrics" :key="metric[0]" class="analytics-efficiency-item"><span>{{ metric[0] }}</span><strong>{{ metric[1] }}</strong></div>
      </div>
      <div v-else class="analytics-efficiency-grid empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '加载失败' : '暂无效率指标') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '当前范围没有有订单业务日') }}</span></div>
    </section>
    <section class="analytics-revenue-card" aria-labelledby="analytics-revenue-title">
      <div class="analytics-section-heading"><div><span class="analytics-eyebrow">当日结算及充值本金</span><h2 id="analytics-revenue-title">结算构成（含会员消费）</h2></div><strong>{{ mode === 'ready' && revenueComplete ? factText(revenueTotal, '元', false) : '—' }}</strong></div>
      <div v-if="mode === 'ready' && revenueRows.length" class="analytics-revenue-mix">
        <div class="analytics-revenue-track" role="img" :aria-label="'当日收入构成，总计 ' + factText(revenueTotal, '元', false)">
          <span v-for="row in revenueRows" :key="row.label" class="analytics-revenue-segment" :style="{ width: row.share + '%', backgroundColor: row.color }" :title="row.label + ' ' + factText(row.value, '元', false)"></span>
        </div>
        <div class="analytics-revenue-legend">
          <div v-for="row in revenueRows" :key="row.label" class="analytics-revenue-legend-item"><i class="analytics-donut-dot" :style="{ backgroundColor: row.color }"></i><span>{{ row.label }}</span><strong>{{ factText(row.value, '元', false) }}</strong><b>{{ row.share.toFixed(1) }}%</b></div>
        </div>
      </div>
      <div v-else class="analytics-revenue-mix empty-state"><strong>{{ mode === 'loading' ? '正在加载' : (mode === 'error' ? '加载失败' : '暂无收入构成') }}</strong><span>{{ mode === 'error' ? message : (mode === 'loading' ? '' : '当前业务日没有可展示的金额') }}</span></div>
    </section>
  `,
};
export const PetrolAnalyticsToday = { render: function(payload) {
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
    },
factText };
