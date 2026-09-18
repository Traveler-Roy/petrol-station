const { createApp } = window.PetrolVue || {};

const AnalyticsTrendChart = {
  props: ["model"],
  data() { return { current: this.model }; },
  methods: { setModel(model) { this.current = model; } },
  template: `
    <div v-if="current.empty" class="empty-state">
      <strong>{{ current.title || '暂无趋势' }}</strong>
      <span>{{ current.note || '导入订单明细后显示' }}</span>
    </div>
    <template v-else>
      <span class="analytics-chart-unit">单位：{{ current.unit }}</span>
      <span class="analytics-chart-average-label">日均 {{ current.average }} {{ current.unit }}</span>
      <div class="analytics-trend-plot">
        <div class="analytics-y-axis"><span v-for="tick in current.ticks" :key="tick">{{ tick }}</span></div>
        <div class="analytics-average-line" :style="{ bottom: current.averageBottom + '%' }"></div>
        <div class="analytics-bar-series">
          <div v-for="item in current.items" :key="item.businessDate" class="analytics-bar-item">
            <button class="analytics-bar" :class="{ selected: item.selected }" type="button" :data-analytics-trend-date="item.businessDate" :aria-pressed="item.selected ? 'true' : 'false'" :aria-label="item.title" :title="item.title" :style="{ height: item.height + '%' }">
              <span class="analytics-extreme-marker" :class="item.markerClass" :hidden="!item.marker">{{ item.marker }}</span>
              <span class="analytics-chart-tooltip">{{ item.value }} {{ current.unit }}</span>
            </button>
            <small>{{ item.shortDate }}</small>
          </div>
        </div>
      </div>
    </template>
  `,
};

let record = null;

function ensureMounted(target, model) {
  if (record && target.__vue_app__ !== record.app) record = null;
  if (!record) {
    target.textContent = "";
    const app = createApp(AnalyticsTrendChart, { model });
    record = { app, instance: app.mount(target) };
  }
  return record;
}

window.PetrolAnalyticsTrendChart = {
  render(model) {
    const target = document.getElementById("analytics-trend-chart");
    if (!target || !createApp) return false;
    target.className = model.empty ? "analytics-trend-chart empty-state" : "analytics-trend-chart";
    target.setAttribute("role", "img");
    target.setAttribute("aria-label", model.ariaLabel);
    ensureMounted(target, model).instance.setModel(model);
    return true;
  },
  setState(title, note) {
    return this.render({ empty: true, title, note, unit: "", average: "", averageBottom: 0, ticks: [], items: [], ariaLabel: title });
  },
};
