var PetrolCustomerProfileBundle = (() => {
  // frontend/customer-profile.js
  var { createApp } = window.PetrolVue || {};
  function maskPhone(value) {
    const text = String(value || "").trim();
    return /^\d{11}$/.test(text) ? `${text.slice(0, 3)}****${text.slice(-4)}` : text;
  }
  var CustomerProfile = {
    props: ["detail"],
    methods: { maskPhone },
    template: `<header class="customer-profile-header"><div class="customer-profile-identity"><div class="customer-profile-title"><h2>{{ detail.customer_id || '\u672A\u547D\u540D\u5BA2\u6237' }}</h2><span class="analytics-segment-chip">{{ detail.rfm_segment_label || '\u5206\u7FA4\u5F85\u5224\u65AD' }}</span></div><p><span>{{ maskPhone(detail.phone) || '\u624B\u673A\u53F7\u672A\u8BB0\u5F55' }}</span><span>{{ detail.plate || '\u8F66\u724C\u672A\u8BB0\u5F55' }}</span><span>{{ detail.favorite_oil ? '\u5E38\u8D2D ' + detail.favorite_oil : '\u6CB9\u54C1\u504F\u597D\u5F85\u5224\u65AD' }}</span></p><small>\u6700\u8FD1\u5230\u7AD9\uFF1A{{ detail.last_business_date || '\u2014' }}</small></div><div class="customer-profile-actions"><button type="button" class="primary-button" data-customer-operation="followup">\u8BB0\u5F55\u8DDF\u8FDB</button><button type="button" class="secondary-button" data-customer-operation="reminder">\u8BBE\u7F6E\u63D0\u9192</button><button type="button" class="secondary-button" data-customer-operation="postpone">\u6682\u7F13\u8DDF\u8FDB</button></div></header>`
  };
  var app = null;
  function dispose() {
    if (app) {
      app.unmount();
      app = null;
    }
  }
  window.PetrolCustomerProfile = {
    render(detail) {
      const body = document.getElementById("customer-detail-content");
      if (!body || !createApp) return;
      dispose();
      const mount = document.createElement("div");
      mount.className = "customer-profile-vue-mount";
      body.appendChild(mount);
      app = createApp(CustomerProfile, { detail: detail || {} });
      app.mount(mount);
    },
    dispose
  };
})();
