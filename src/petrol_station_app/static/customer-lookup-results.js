var PetrolCustomerLookupResultsBundle = (() => {
  // frontend/customer-lookup-results.js
  var { createApp } = window.PetrolVue || {};
  var CustomerLookupResults = {
    props: ["model"],
    data() {
      return { current: this.model };
    },
    methods: {
      setModel(model) {
        this.current = model;
      },
      activate(item) {
        const handler = this.current && this.current.onSelect;
        if (typeof handler === "function" && item && item.selectable) handler(item.customerId);
      }
    },
    template: `
    <template v-if="!current.hidden">
      <div v-if="!current.items.length" class="analytics-customer-empty empty-state"><strong>{{ current.emptyMessage }}</strong></div>
      <template v-else>
        <template v-for="item in current.items" :key="item.key">
          <button v-if="item.selectable" type="button" class="customer-lookup-result" @click="activate(item)"><div class="customer-lookup-identity"><strong>{{ item.identity }}</strong><span>{{ item.contact }}</span></div><p>{{ item.facts }}</p></button>
          <article v-else class="customer-lookup-result"><div class="customer-lookup-identity"><strong>{{ item.identity }}</strong><span>{{ item.contact }}</span></div><p>{{ item.facts }}</p></article>
        </template>
      </template>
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
