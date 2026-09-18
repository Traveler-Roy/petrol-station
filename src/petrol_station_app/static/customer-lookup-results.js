var PetrolCustomerLookupResultsBundle = (() => {
  // frontend/customer-lookup-results.js
  var { createApp } = window.PetrolVue || {};
  var CustomerLookupResults = {
    props: ["model"],
    data() {
      return { current: this.model };
    },
    methods: { setModel(model) {
      this.current = model;
    } },
    template: `
    <template v-if="!current.hidden">
      <div v-if="!current.items.length" class="analytics-customer-empty empty-state"><strong>{{ current.emptyMessage }}</strong></div>
      <article v-else v-for="item in current.items" :key="item.key" class="customer-lookup-result"><div class="customer-lookup-identity"><strong>{{ item.identity }}</strong><span>{{ item.contact }}</span></div><p>{{ item.facts }}</p></article>
    </template>
  `
  };
  var apps = /* @__PURE__ */ new Map();
  window.PetrolCustomerLookupResults = {
    render(targetId, model) {
      const target = document.getElementById(targetId);
      if (!target || !createApp) return false;
      let record = apps.get(target);
      if (record && target.__vue_app__ !== record.app) record = null;
      if (!record) {
        target.textContent = "";
        const app = createApp(CustomerLookupResults, { model });
        record = { app, instance: app.mount(target) };
        apps.set(target, record);
      }
      record.instance.setModel(model);
      return true;
    },
    clear(targetId) {
      return this.render(targetId, { hidden: true, items: [], emptyMessage: "" });
    }
  };
})();
