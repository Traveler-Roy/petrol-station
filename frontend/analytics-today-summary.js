
import { reactive } from "vue";
const panelState = reactive({ mode: "loading", payload: null, message: "" });

const currency = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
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
  emits: ["retry"],
  data: () => panelState,
  computed: {
    summary() { return this.payload?.current_day_summary || {}; },
    currentDate() {
      return this.payload?.selected_business_date || this.payload?.current_business_date || this.payload?.data_quality?.cutoff || "—";
    },
    hasBusinessDay() {
      if (!this.payload?.selected_business_date) return this.payload?.data_quality?.confirmed_day_count > 0;
      return this.payload.current_day_has_orders || Object.values(this.summary.metrics || {}).some(metric => metric.value != null);
    },
    kpis() {
      return [
        ["销售结算", factText(this.summary.paid_amount, "元", true), factText(this.summary.paid_amount, "元")],
        ["油品销量", factText(this.summary.volume_liters, "升")],
        ["油品订单", factText(this.summary.fuel_order_count, "笔")],
        ["充值本金", factText(this.summary.recharge_amount, "元", true), factText(this.summary.recharge_amount, "元")],
      ];
    },
    mix() {
      const rows = [["销售结算", this.summary.paid_amount], ["充值本金", this.summary.recharge_amount]].map(([label, raw]) => ({
        label, value: raw == null || String(raw).trim() === "" || !Number.isFinite(Number(raw)) ? null : Number(raw),
      }));
      const filled = rows.filter(row => row.value !== null);
      const total = filled.length ? filled.reduce((sum, row) => sum + row.value, 0) : null;
      const complete = filled.length === rows.length;
      const showShares = complete && total > 0 && filled.every(row => row.value >= 0);
      return { rows: rows.map(row => ({ ...row, share: showShares ? row.value / total * 100 : null })), total, complete, showShares };
    },
  },
  methods: {
    factText,
    amount(value) { return value === null ? "—" : currency.format(value) + " 元"; },
  },
  template: `
    <section class="day-card day-overview" aria-labelledby="analytics-current-day-title">
      <header class="day-card-heading">
        <h2 id="analytics-current-day-title">业务日经营概况 <time v-if="mode === 'ready'" :aria-label="'所选业务日 ' + currentDate">{{ currentDate }}</time></h2>
        <div v-if="mode === 'ready' && hasBusinessDay" class="day-status">
          <span>覆盖 1 个业务日</span>
          <strong :class="{ verified: summary.completeness?.complete }" title="已有资料的核对状态">{{ summary.completeness?.complete ? '资料已核对' : summary.completeness?.accepted_volume_difference_days?.length ? '正式报表已接受销量差额' : '资料待核对' }}</strong>
        </div>
      </header>
      <template v-if="mode === 'ready' && hasBusinessDay">
        <dl class="day-kpis"><div v-for="metric in kpis" :key="metric[0]">
          <dt>{{ metric[0] }}</dt><dd :title="metric[2]">{{ metric[1] }}</dd><small v-if="metric[0] === '销售结算'">含会员消费</small>
        </div></dl>
        <dl class="day-secondary">
          <div><dt>平均客单</dt><dd>{{ factText(summary.average_ticket, '元') }}</dd></div>
          <div><dt>平均每单</dt><dd>{{ factText(summary.average_volume_per_order, '升') }}</dd></div>
          <div><dt>资金净流入</dt><dd>{{ factText(summary.net_cash_inflow, '元', true) }}</dd><small v-if="summary.net_cash_inflow == null">资料不全</small></div>
        </dl>
      </template>
      <p v-else class="day-feedback" role="status">{{ mode === 'loading' ? '正在读取当日数据…' : mode === 'error' ? message : '暂无订单业务日或已填经营资料' }}
        <button v-if="mode === 'error'" type="button" @click="$emit('retry')">重试</button>
      </p>
    </section>
    <section v-if="mode === 'ready' && hasBusinessDay" class="day-card day-mix" aria-labelledby="analytics-revenue-title">
      <header class="day-card-heading"><h2 id="analytics-revenue-title">销售结算与充值本金</h2>
        <div class="day-mix-total">{{ mix.complete ? '两项合计' : '已填小计' }} <strong>{{ amount(mix.total) }}</strong></div>
      </header>
      <div v-if="mix.showShares" class="day-mix-track" aria-hidden="true">
        <span v-for="row in mix.rows" :key="row.label" :style="{width: row.share + '%'}">{{ row.share >= 7 ? row.share.toFixed(1) + '%' : '' }}</span>
      </div>
      <div class="day-mix-legend"><div v-for="row in mix.rows" :key="row.label">
        <i aria-hidden="true"></i><span>{{ row.label }}</span><b>{{ amount(row.value) }}<template v-if="row.share !== null"> · {{ row.share.toFixed(1) }}%</template></b>
      </div></div>
    </section>`,
};

export const PetrolAnalyticsToday = {
  render(payload) { Object.assign(panelState, { mode: "ready", payload, message: "" }); },
  setLoading() { Object.assign(panelState, { mode: "loading", payload: null, message: "" }); },
  setError(message) { Object.assign(panelState, { mode: "error", payload: null, message: message || "加载失败，请稍后重试。" }); },
  factText,
};
