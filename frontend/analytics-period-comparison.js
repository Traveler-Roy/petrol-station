import { PetrolStationAPI } from "./api.js";
import { trendMetrics, previousRange, formatValue } from "./analytics-trend-model.js";

const metrics = [trendMetrics[0], { ...trendMetrics[1], label: "泵码净销量" },
  { key: "net_cash_inflow", label: "资金净流入", unit: "元" }, trendMetrics[2]];
const fields = [["current_start", "本期开始"], ["current_end", "本期结束"], ["previous_start", "对比期开始"], ["previous_end", "对比期结束"]];

export const AnalyticsPeriodComparison = {
  props: ["start", "end"],
  data() {
    const dates = previousRange(this.start, this.end);
    return { mode: "previous", dates, draft: { ...dates }, editing: false, result: null, error: "", requestId: 0, fields, metrics };
  },
  computed: {
    previousEmpty() { return this.result && !Object.keys(this.result.previous.sources).length; },
    previousDates() {
      if (this.mode !== "year") return [this.dates.previous_start, this.dates.previous_end];
      const days = this.result?.previous.business_dates;
      return days?.length ? [days[0], days[days.length - 1]] : [];
    },
  },
  mounted() { this.load(); },
  beforeUnmount() { this.requestId++; this.controller?.abort(); },
  methods: {
    formatValue,
    async load() {
      const id = ++this.requestId;
      this.controller?.abort();
      this.controller = new AbortController();
      this.error = "";
      this.result = null;
      const year = this.mode === "year";
      const query = new URLSearchParams(year ? { start: this.dates.current_start, end: this.dates.current_end } : this.dates);
      query.set("cutoff", this.end);
      try {
        const response = await PetrolStationAPI.request(`/api/analytics/${year ? "year-over-year" : "period-comparison"}?${query}`, {
          signal: this.controller.signal,
        });
        if (id === this.requestId) this.result = response;
      } catch (error) {
        if (id === this.requestId) this.error = error.message;
      }
    },
    edit() {
      this.draft = { ...this.dates };
      if (this.previousDates.length) [this.draft.previous_start, this.draft.previous_end] = this.previousDates;
      this.editing = true;
    },
    select(event) {
      const mode = event.target.value;
      if (mode === "custom") { event.target.value = this.mode; this.edit(); return; }
      this.editing = false;
      this.mode = mode;
      this.dates = previousRange(this.start, this.end);
      this.load();
    },
    apply() {
      this.dates = { ...this.draft };
      this.mode = "custom";
      this.editing = false;
      this.load();
    },
    rate(row) {
      if (row.status === "new") return "新增";
      if (row.relative_change == null) return "—";
      const percent = Number(row.relative_change) * 100;
      return (percent > 0 ? "+" : "") + percent.toFixed(1) + "%";
    },
  },
  template: `
    <section class="day-card trends-card" aria-labelledby="trends-compare-heading">
      <header class="day-card-heading">
        <div><h2 id="trends-compare-heading">区间对比</h2>
          <p class="trends-caption">本期 {{ dates.current_start }} 至 {{ dates.current_end }}
            <span v-if="previousDates.length">对比期 {{ previousDates.join(' 至 ') }}</span></p></div>
        <div class="trends-controls">
          <select aria-label="对比方式" :value="mode" @change="select">
            <option value="previous">对比前一等长区间</option><option value="year">对比去年同期</option><option value="custom">自定义区间</option>
          </select>
          <button type="button" class="trends-link" :aria-expanded="editing" @click="editing ? editing = false : edit()">对比设置</button>
        </div>
      </header>
      <form v-if="editing" @submit.prevent="apply" class="trends-settings">
        <label v-for="[key,label] in fields" :key="key">{{ label }}
          <input type="date" required v-model="draft[key]" :max="end" :min="key === 'current_end' ? draft.current_start : key === 'previous_end' ? draft.previous_start : undefined">
        </label>
        <button type="submit" class="trends-apply">应用对比</button>
      </form>
      <p v-if="error" class="day-feedback" role="alert">{{ error }} <button @click="load">重试</button></p>
      <p v-else-if="!result" class="day-feedback" role="status">正在读取区间数据…</p>
      <div v-else-if="previousEmpty" class="trends-empty"><span aria-hidden="true">ⓘ</span><div><strong>上期无可比数据</strong><p>可更换对比区间，或补充历史业务日后查看各项增减。</p></div></div>
      <template v-else>
        <div class="day-table-wrap"><table class="day-breakdown-table trends-comparison-table">
          <thead><tr><th scope="col">指标</th><th scope="col">本期</th><th scope="col">对比期</th><th scope="col">增减</th><th scope="col">变化率</th></tr></thead>
          <tbody><tr v-for="m in metrics" :key="m.key"><th scope="row">{{ m.label }}（{{ m.unit }}）</th>
            <td>{{ formatValue(result.comparison[m.key].recent, m.unit) }}</td><td>{{ formatValue(result.comparison[m.key].previous, m.unit) }}</td>
            <td>{{ formatValue(result.comparison[m.key].absolute_change, m.unit) }}</td><td>{{ rate(result.comparison[m.key]) }}</td></tr></tbody>
        </table></div>
        <p v-if="!result.completeness.complete" class="trends-caption">缺少计算依据的指标显示为「—」。<span v-if="result.current.completeness.accepted_volume_difference_days?.length || result.previous.completeness.accepted_volume_difference_days?.length">本期有 {{ result.current.completeness.accepted_volume_difference_days?.length || 0 }} 日、对比期有 {{ result.previous.completeness.accepted_volume_difference_days?.length || 0 }} 日已接受出表销量差额。</span></p>
      </template>
    </section>`,
};
