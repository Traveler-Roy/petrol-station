import { AnalyticsPeriodComparison } from "./analytics-period-comparison.js";
import { trendMetrics, trendPeriod, formatValue } from "./analytics-trend-model.js";

export const AnalyticsTrends = {
  components: { AnalyticsPeriodComparison },
  props: ["payload", "error"],
  emits: ["retry"],
  data: () => ({
    range: "month", selected: trendMetrics[0], metrics: trendMetrics,
    ranges: [["week", "近7个业务日"], ["month", "近30个自然日"], ["year", "近12个月"]],
  }),
  computed: {
    period() { return this.payload ? trendPeriod(this.payload, this.range) : null; },
    availableRows() { return this.period.rows.filter(row => row[this.selected.key] != null); },
    maxValue() { return Math.max(0, ...this.availableRows.map(row => Math.abs(Number(row[this.selected.key])))); },
    note() {
      if (!this.period.rows.length) return "所选区间暂无记录";
      const missing = this.period.missing;
      const coverage = this.range === "week" ? "已列出全部有订单的业务日" :
        '其余 ' + missing + (this.period.monthly ? " 个月" : " 天") + "无记录";
      return [missing > 0 ? coverage : "", this.availableRows.length < 2 ? "当前指标资料不足，暂不能判断走势" : ""].filter(Boolean).join("，");
    },
  },
  methods: { formatValue },
  template: `
    <section class="day-card trends-card" aria-labelledby="trends-heading">
      <header class="day-card-heading">
        <div><h2 id="trends-heading">经营趋势</h2>
          <p v-if="period" class="trends-caption">{{ period.start }} 至 {{ period.end }} · {{ period.count }} 天有记录 · {{ period.unconfirmed }} 天待核对<span v-if="period.accepted"> · {{ period.accepted }} 天已接受出表销量差额</span></p>
        </div>
        <div v-if="period" class="trends-controls">
          <div class="trends-segment" role="group" aria-label="趋势范围">
            <button v-for="[key, label] in ranges" :key="key" type="button" :aria-pressed="range === key" @click="range = key">{{ label }}</button>
          </div>
          <details class="day-scope"><summary>统计说明 ⓘ</summary><div>近7个业务日按有订单的日期选取，近30个自然日和近12个月截至所选业务日。销售结算含会员消费，资金净流入单列。小计只汇总已有资料，缺项显示为「—」。</div></details>
        </div>
      </header>
      <template v-if="period">
        <h3>已记录小计</h3>
        <dl class="day-kpis trends-kpis"><div v-for="metric in metrics" :key="metric.key"><dt>{{ metric.label }}</dt>
          <dd>{{ formatValue(period.totals[metric.key], metric.unit) }} <small v-if="period.totals[metric.key] != null">{{ metric.unit }}</small></dd></div></dl>
        <div class="day-card-heading trends-series-heading"><h3>{{ period.monthly ? '按月查看' : '按日查看' }}</h3>
          <div class="trends-segment" role="group" aria-label="趋势指标"><button type="button" v-for="metric in metrics" :key="metric.key" :aria-pressed="selected.key === metric.key" @click="selected = metric">{{ metric.short }}</button></div>
        </div>
        <ul v-if="period.rows.length" class="trends-series" :aria-label="selected.label">
          <li v-for="row in period.rows" :key="row.date"><time :datetime="row.date">{{ row.date }}</time>
            <span class="trends-track" v-if="period.rows.length > 1 && maxValue && row[selected.key] != null" aria-hidden="true"><i :style="{width: Math.abs(row[selected.key]) / maxValue * 100 + '%'}"></i></span>
            <strong>{{ formatValue(row[selected.key], selected.unit) }} <small v-if="row[selected.key] != null">{{ selected.unit }}</small></strong>
          </li>
        </ul>
        <p v-if="note" class="trends-caption">{{ note }}。</p>
      </template>
      <p v-else class="day-feedback" role="status">{{ error || '正在读取经营趋势…' }} <button v-if="error" @click="$emit('retry')">重试</button></p>
    </section>
    <AnalyticsPeriodComparison v-if="period" :key="range + period.end" :start="period.start" :end="period.end" />
  `,
};
