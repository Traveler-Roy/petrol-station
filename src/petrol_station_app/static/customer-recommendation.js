var PetrolCustomerRecommendationBundle = (() => {
  // frontend/customer-recommendation.js
  var { createApp } = window.PetrolVue || {};
  function reasons(detail) {
    const source = String(detail.action_reason || detail.rfm_reason || "").trim();
    return source ? source.split(/[；;。\n]+/).map((item) => item.trim()).filter(Boolean).slice(0, 3) : ["\u5F53\u524D\u6570\u636E\u4E0D\u8DB3\uFF0C\u6682\u4E0D\u80FD\u5F62\u6210\u53EF\u9760\u63A8\u8350\u539F\u56E0\u3002"];
  }
  var CustomerRecommendation = { props: ["detail"], methods: { reasons }, template: `<section class="customer-recommendation-card"><div class="customer-recommendation-result"><strong>\u63A8\u8350\u7ED3\u8BBA</strong><p class="customer-recommendation-sentence">{{ detail.suggested_action || detail.action_label || '\u5F53\u524D\u6570\u636E\u6CA1\u6709\u751F\u6210\u660E\u786E\u7684\u884C\u52A8\u5EFA\u8BAE\u3002' }}</p></div><div class="customer-recommendation-reason"><strong>\u63A8\u8350\u539F\u56E0</strong><ul class="customer-recommendation-list"><li v-for="reason in reasons(detail)" :key="reason">{{ reason }}</li></ul></div></section>` };
  var app = null;
  function dispose() {
    if (app) {
      app.unmount();
      app = null;
    }
  }
  window.PetrolCustomerRecommendation = { render(detail) {
    const body = document.getElementById("customer-detail-content");
    if (!body || !createApp) return;
    dispose();
    const mount = document.createElement("div");
    mount.className = "customer-recommendation-vue-mount";
    body.appendChild(mount);
    app = createApp(CustomerRecommendation, { detail: detail || {} });
    app.mount(mount);
  }, dispose };
})();
