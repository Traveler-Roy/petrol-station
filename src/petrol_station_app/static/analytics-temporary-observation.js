var PetrolAnalyticsTemporaryObservationBundle = (() => {
  // frontend/analytics-temporary-observation.js
  var { createApp } = window.PetrolVue || {};
  var AnalyticsTemporaryObservation = {
    data() {
      return { model: null };
    },
    methods: { render(model) {
      this.model = model || null;
    } },
    template: `
    <section v-if="model" class="analytics-temporary-card" aria-label="\u672A\u786E\u8BA4\u4E1A\u52A1\u65E5"><div class="analytics-temporary"><p class="analytics-temporary-message">{{ model.message }}</p><div class="analytics-temporary-metrics"><div v-for="item in model.items" :key="item.label" class="analytics-temporary-item"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></div></div></section>
  `
  };
  var mounted = false;
  var app = null;
  function mountAnalyticsTemporaryObservation() {
    const mount = document.getElementById("analytics-temporary-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(AnalyticsTemporaryObservation).mount(mount);
    mounted = true;
  }
  window.PetrolAnalyticsTemporaryObservation = { render(model) {
    mountAnalyticsTemporaryObservation();
    if (app) app.render(model);
  } };
  mountAnalyticsTemporaryObservation();
})();
