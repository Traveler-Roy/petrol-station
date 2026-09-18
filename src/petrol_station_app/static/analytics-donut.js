var PetrolAnalyticsDonutBundle = (() => {
  // frontend/analytics-donut.js
  var { createApp } = window.PetrolVue || {};
  var AnalyticsDonut = {
    props: ["model"],
    data() {
      return { current: this.model };
    },
    methods: { setModel(model) {
      this.current = model;
    } },
    template: `
    <div v-if="current.empty" class="empty-state"><strong>{{ current.title || '\u6682\u65E0\u6570\u636E' }}</strong><span>{{ current.emptyNote }}</span></div>
    <template v-else>
      <div class="analytics-donut-figure">
        <svg viewBox="0 0 200 200" role="img" :aria-label="current.ariaLabel">
          <circle v-for="slice in current.slices" :key="slice.key" cx="100" cy="100" r="78" fill="none" :stroke="slice.color" stroke-width="34" :stroke-dasharray="slice.dasharray" :stroke-dashoffset="slice.dashoffset" transform="rotate(-90 100 100)"></circle>
        </svg>
        <div class="analytics-donut-center"><strong>{{ current.total }}</strong><span>{{ current.unit }}</span></div>
      </div>
      <div class="analytics-donut-legend">
        <div v-for="item in current.items" :key="item.key" class="analytics-donut-legend-row"><i class="analytics-donut-dot" :style="{ backgroundColor: item.color }"></i><strong>{{ item.name }}</strong><span>{{ item.detail }}</span><b>{{ item.percent }}</b></div>
      </div>
    </template>
  `
  };
  var records = /* @__PURE__ */ new Map();
  window.PetrolAnalyticsDonut = {
    render(targetId, model) {
      const target = document.getElementById(targetId);
      if (!target || !createApp) return false;
      let record = records.get(target);
      if (record && target.__vue_app__ !== record.app) record = null;
      if (!record) {
        target.textContent = "";
        const app = createApp(AnalyticsDonut, { model });
        record = { app, instance: app.mount(target) };
        records.set(target, record);
      }
      target.className = model.empty ? "analytics-large-donut empty-state" : "analytics-large-donut";
      record.instance.setModel(model);
      return true;
    },
    setState(targetId, title, note) {
      return this.render(targetId, { empty: true, title, emptyNote: note, unit: "", total: "", ariaLabel: title, slices: [], items: [] });
    }
  };
})();
