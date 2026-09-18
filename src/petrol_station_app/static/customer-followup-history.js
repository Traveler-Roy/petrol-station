var PetrolCustomerFollowupHistoryBundle = (() => {
  // frontend/customer-followup-history.js
  var { createApp } = window.PetrolVue || {};
  var CustomerFollowupHistory = {
    props: ["items"],
    template: `
    <section class="customer-detail-card customer-followup-card">
      <div class="customer-card-heading"><h3>\u5386\u53F2\u8DDF\u8FDB</h3></div>
      <p v-if="!items.length" class="customer-compact-empty">\u6682\u65E0\u5386\u53F2\u8DDF\u8FDB\u8BB0\u5F55\u3002</p>
      <div v-else class="customer-followup-timeline">
        <article v-for="item in items" :key="item.key" class="customer-followup-row">
          <div><strong>{{ item.label }}</strong><time>{{ item.createdAt }}</time></div>
          <p>{{ item.note }}</p>
        </article>
      </div>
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
  window.PetrolCustomerFollowupHistory = {
    render(parent, items) {
      if (!parent || !createApp) return;
      dispose();
      const mount = document.createElement("div");
      parent.appendChild(mount);
      app = createApp(CustomerFollowupHistory, { items: items || [] });
      app.mount(mount);
    },
    dispose
  };
})();
