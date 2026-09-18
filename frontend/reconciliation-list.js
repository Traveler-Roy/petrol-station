const { createApp } = window.PetrolVue || {};

const ReconciliationList = {
  props: ["model"],
  data() { return { current: this.model || { items: [] } }; },
  methods: { setModel(model) { this.current = model || { items: [] }; } },
  template: `
    <div v-if="!current.items.length" class="reconciliation-list empty-state">
      <strong>等待业务日数据</strong>
      <span>上传订单明细、综合班报和手工补录后展示差异来源。</span>
    </div>
    <div v-else class="reconciliation-list">
      <div v-for="item in current.items" :key="item.key" class="reconcile-row" :class="item.status">
        <strong>{{ item.label }}</strong>
        <span>{{ item.message }}</span>
      </div>
    </div>
  `,
};

const apps = new Map();

window.PetrolReconciliationList = {
  render(targetId, items) {
    const target = document.getElementById(targetId);
    if (!target || !createApp) return false;
    let record = apps.get(target);
    if (record && target.__vue_app__ !== record.app) { apps.delete(target); record = null; }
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
  },
};
