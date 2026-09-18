const { createApp } = window.PetrolVue || {};

const SmartImportResults = {
  props: ["model"],
  template: `
    <p v-for="item in model.items" :key="item.key" :class="item.className">{{ item.text }}</p>
    <section v-if="model.conflict" class="smart-import-replacement-panel">
      <strong>{{ model.conflict.title }}</strong><p>{{ model.conflict.summary }}</p>
      <details class="smart-import-conflict-details"><summary>查看 {{ model.conflict.count }} 条订单的逐字段差异</summary><div class="smart-import-conflict-list"><section v-for="entry in model.conflict.entries" :key="entry.key" class="smart-import-conflict-entry"><strong>{{ entry.title }}</strong><ul><li v-for="difference in entry.differences" :key="difference">{{ difference }}</li></ul></section></div></details>
      <template v-if="!model.conflict.blocked"><label>替换原因<input id="smart-import-replacement-reason" type="text" maxlength="200" placeholder="必填，将写入修订记录"></label><label class="smart-import-mismatch"><input id="smart-import-replacement-impact" type="checkbox"><span>我已核对差异并确认旧订单失效、相关报表需重新生成。</span></label></template>
    </section>
    <p v-if="model.waitingText" class="smart-import-result-waiting">{{ model.waitingText }}</p>
  `,
};

let app = null;

window.PetrolSmartImportResults = {
  render(model) {
    const target = document.getElementById("smart-import-result");
    if (!target || !createApp) return false;
    if (app) app.unmount();
    target.textContent = "";
    app = createApp(SmartImportResults, { model });
    app.mount(target);
    return true;
  },
  clear() {
    const target = document.getElementById("smart-import-result");
    if (!target || !createApp) return false;
    if (app) { app.unmount(); app = null; }
    target.textContent = "";
    return true;
  },
};
