var PetrolCustomerRfmBundle = (() => {
  // frontend/customer-rfm.js
  var { createApp } = window.PetrolVue || {};
  var CustomerRfm = { props: ["model"], template: `<section v-if="model.available" class="customer-detail-card customer-rfm-section"><div class="customer-card-heading"><h3>RFM \u6307\u6807</h3><span>\u672C\u7AD9\u5BA2\u6237\u76F8\u5BF9\u4E94\u6863\u8BC4\u5206</span></div><div class="analytics-detail-rfm-grid"><div v-for="item in model.items" :key="item.key" class="analytics-detail-rfm-card"><strong>{{ item.key }}{{ item.score }}</strong><span>{{ item.label }}</span><b>{{ item.score }}/5</b><span class="customer-rfm-scale"><i v-for="point in 5" :key="point" :class="{ active: point <= item.score }"></i></span><small>{{ item.fact }}</small></div></div></section><section v-else class="customer-detail-card analytics-customer-empty empty-state"><strong>RFM \u6682\u4E0D\u53EF\u5224\u65AD</strong><span>\u5F53\u524D\u5BA2\u6237\u7F3A\u5C11\u8DB3\u591F\u7684\u6709\u6548\u4E1A\u52A1\u65E5\u6570\u636E\u3002</span></section>` };
  var app = null;
  function dispose() {
    if (app) {
      app.unmount();
      app = null;
    }
  }
  window.PetrolCustomerRfm = { render(model) {
    const body = document.getElementById("customer-detail-content");
    if (!body || !createApp) return;
    dispose();
    const mount = document.createElement("div");
    body.appendChild(mount);
    app = createApp(CustomerRfm, { model: model || { available: false } });
    app.mount(mount);
  }, dispose };
})();
