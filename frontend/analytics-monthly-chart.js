const { createApp } = window.PetrolVue || {};

const AnalyticsMonthlyChart = {
  props: ["model"],
  data() { return { current: this.model }; },
  methods: { setModel(model) { this.current = model; } },
  template: `
    <div v-if="current.empty" class="empty-state"><strong>{{ current.title || '暂无月度趋势' }}</strong><span>{{ current.note || '有订单月份会显示在这里' }}</span></div>
    <template v-else>
      <span class="analytics-chart-unit">单位：{{ current.unit }}</span>
      <div class="analytics-monthly-plot"><svg viewBox="0 0 1100 270" preserveAspectRatio="none" role="img" :aria-label="current.ariaLabel"><path :d="current.path" class="analytics-monthly-line"></path><template v-for="point in current.points" :key="point.month"><circle v-if="point.hasData" :cx="point.x" :cy="point.y" :r="point.selected ? 7 : 5" :class="point.selected ? 'analytics-monthly-dot selected' : 'analytics-monthly-dot'"></circle></template></svg></div>
      <div class="analytics-monthly-labels"><button v-for="item in current.labels" :key="item.month" type="button" :class="{ missing: !item.hasData }" :data-analytics-month="item.month" :disabled="!item.hasData" :aria-pressed="item.selected ? 'true' : 'false'" :title="item.title">{{ item.label }}</button></div>
    </template>
  `,
};

let record = null;

function ensureMounted(target, model) {
  if (record && target.__vue_app__ !== record.app) record = null;
  if (!record) {
    target.textContent = "";
    const app = createApp(AnalyticsMonthlyChart, { model });
    record = { app, instance: app.mount(target) };
  }
  return record;
}

window.PetrolAnalyticsMonthlyChart = {
  render(model) {
    const target = document.getElementById("analytics-monthly-chart");
    if (!target || !createApp) return false;
    target.className = model.empty ? "analytics-monthly-chart empty-state" : "analytics-monthly-chart";
    ensureMounted(target, model).instance.setModel(model);
    return true;
  },
  setState(title, note) {
    return this.render({ empty: true, title, note, unit: "", ariaLabel: title, path: "", points: [], labels: [] });
  },
};
