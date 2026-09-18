var PetrolCustomerTrendBundle = (() => {
  // frontend/customer-trend.js
  var { createApp } = window.PetrolVue || {};
  var CustomerTrend = {
    props: ["model"],
    template: `
    <section class="customer-detail-card customer-trend-card">
      <div class="customer-card-heading"><h3>\u6D88\u8D39\u8D8B\u52BF</h3><span>\u91D1\u989D\u4E0E\u5230\u7AD9\u6B21\u6570\u62C6\u5206\u663E\u793A</span></div>
      <p v-if="!model.items.length" class="customer-compact-empty">\u6682\u65E0\u9010\u65E5\u6D88\u8D39\u6570\u636E\u3002</p>
      <p v-else-if="model.items.length === 1" class="customer-single-consumption">{{ model.singleSummary }}</p>
      <template v-else>
        <div class="customer-trend-chart">
          <div v-for="item in model.items" :key="item.date" class="customer-trend-column">
            <span class="customer-trend-amount">{{ item.amountText }}\u5143</span>
            <span class="customer-trend-bar" :style="{ height: item.height + 'px' }"></span>
            <span class="customer-trend-date">{{ item.date }}</span>
          </div>
        </div>
        <div class="customer-visit-strip"><strong>\u5230\u7AD9\u6B21\u6570</strong><span v-for="item in model.items" :key="item.date + '-visits'">{{ item.date }} {{ item.visits }}\u6B21</span></div>
      </template>
    </section>
  `
  };
  var app = null;
  function dispose() {
    if (app) {
      app.unmount();
      app = null;
    }
  }
  window.PetrolCustomerTrend = {
    render(parent, model) {
      if (!parent || !createApp) return;
      dispose();
      const mount = document.createElement("div");
      parent.appendChild(mount);
      app = createApp(CustomerTrend, { model: model || { items: [], singleSummary: "" } });
      app.mount(mount);
    },
    dispose
  };
})();
