var PetrolAnalyticsSelectionSummaryBundle = (() => {
  // frontend/analytics-selection-summary.js
  var { createApp } = window.PetrolVue || {};
  var AnalyticsSelectionSummary = {
    props: ["model"],
    data() {
      return { current: this.model };
    },
    methods: { setModel(model) {
      this.current = model;
    } },
    template: `
    <span v-if="current.empty">{{ current.emptyText }}</span>
    <template v-else><strong>{{ current.title }}</strong><span v-for="item in current.items" :key="item">{{ item }}</span></template>
  `
  };
  var records = /* @__PURE__ */ new Map();
  window.PetrolAnalyticsSelectionSummary = {
    render(targetId, model) {
      const target = document.getElementById(targetId);
      if (!target || !createApp) return false;
      let record = records.get(target);
      if (record && target.__vue_app__ !== record.app) record = null;
      if (!record) {
        target.textContent = "";
        const app = createApp(AnalyticsSelectionSummary, { model });
        record = { app, instance: app.mount(target) };
        records.set(target, record);
      }
      record.instance.setModel(model);
      return true;
    }
  };
})();
