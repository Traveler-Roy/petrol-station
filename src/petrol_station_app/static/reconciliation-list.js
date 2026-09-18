var PetrolReconciliationListBundle = (() => {
  // frontend/reconciliation-list.js
  var { createApp } = window.PetrolVue || {};
  var ReconciliationList = {
    props: ["model"],
    data() {
      return { current: this.model || { items: [] } };
    },
    methods: { setModel(model) {
      this.current = model || { items: [] };
    } },
    template: `
    <div v-if="!current.items.length" class="reconciliation-list empty-state">
      <strong>\u7B49\u5F85\u4E1A\u52A1\u65E5\u6570\u636E</strong>
      <span>\u4E0A\u4F20\u8BA2\u5355\u660E\u7EC6\u3001\u7EFC\u5408\u73ED\u62A5\u548C\u624B\u5DE5\u8865\u5F55\u540E\u5C55\u793A\u5DEE\u5F02\u6765\u6E90\u3002</span>
    </div>
    <div v-else class="reconciliation-list">
      <div v-for="item in current.items" :key="item.key" class="reconcile-row" :class="item.status">
        <strong>{{ item.label }}</strong>
        <span>{{ item.message }}</span>
      </div>
    </div>
  `
  };
  var apps = /* @__PURE__ */ new Map();
  window.PetrolReconciliationList = {
    render(targetId, items) {
      const target = document.getElementById(targetId);
      if (!target || !createApp) return false;
      let record = apps.get(target);
      if (record && target.__vue_app__ !== record.app) {
        apps.delete(target);
        record = null;
      }
      if (!record) {
        target.textContent = "";
        const app = createApp(ReconciliationList, { model: { items: items || [] } });
        record = { app, instance: app.mount(target) };
        apps.set(target, record);
      }
      record.instance.setModel({ items: items || [] });
      return true;
    },
    dispose(targetId) {
      const target = document.getElementById(targetId);
      const record = target && apps.get(target);
      if (!record) return false;
      if (target.isConnected && target.__vue_app__ === record.app) record.app.unmount();
      apps.delete(target);
      return true;
    }
  };
})();
