const { createApp } = window.PetrolVue || {};

const SourceBatches = {
  props: ["items"],
  template: `
    <article v-for="item in items" :key="item.id" class="import-row source-batch-row">
      <div class="import-row-main"><strong>{{ item.filename }}</strong><span>导入时间 {{ item.createdAt }}</span></div>
      <div class="import-row-counts"><span>油品 {{ item.counts.fuel }}</span><span>充值 {{ item.counts.recharge }}</span><span>便利店 {{ item.counts.store }}</span><strong>合计 {{ item.counts.total }}</strong></div>
      <button type="button" class="ghost-button danger" :data-delete-source="item.id">删除</button>
    </article>
  `,
};

let app = null;
window.PetrolSourceBatches = {
  render(items) {
    const target = document.getElementById("source-batches-list");
    if (!target || !createApp) return false;
    if (app) app.unmount();
    target.textContent = "";
    app = createApp(SourceBatches, { items: items || [] });
    app.mount(target);
    return true;
  },
};
