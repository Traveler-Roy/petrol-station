const { createApp } = window.PetrolVue || {};

const AnalyticsTemporaryObservation = {
  data() { return { model: null }; },
  methods: { render(model) { this.model = model || null; } },
  template: `
    <section v-if="model" class="analytics-temporary-card" aria-label="未确认业务日"><div class="analytics-temporary"><p class="analytics-temporary-message">{{ model.message }}</p><div class="analytics-temporary-metrics"><div v-for="item in model.items" :key="item.label" class="analytics-temporary-item"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></div></div></section>
  `,
};
let mounted = false;
let app = null;
function mountAnalyticsTemporaryObservation() { const mount = document.getElementById("analytics-temporary-app"); if (!mount || mounted || !createApp) return; app = createApp(AnalyticsTemporaryObservation).mount(mount); mounted = true; }
window.PetrolAnalyticsTemporaryObservation = { render(model) { mountAnalyticsTemporaryObservation(); if (app) app.render(model); } };
mountAnalyticsTemporaryObservation();
