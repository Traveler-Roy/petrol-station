var PetrolSourceBatchesBundle = (() => {
  // frontend/source-batches.js
  var { createApp } = window.PetrolVue || {};
  var SourceBatches = {
    props: ["items"],
    template: `
    <article v-for="item in items" :key="item.id" class="import-row source-batch-row">
      <div class="import-row-main"><strong>{{ item.filename }}</strong><span>\u5BFC\u5165\u65F6\u95F4 {{ item.createdAt }}</span></div>
      <div class="import-row-counts"><span>\u6CB9\u54C1 {{ item.counts.fuel }}</span><span>\u5145\u503C {{ item.counts.recharge }}</span><span>\u4FBF\u5229\u5E97 {{ item.counts.store }}</span><strong>\u5408\u8BA1 {{ item.counts.total }}</strong></div>
      <button type="button" class="ghost-button danger" :data-delete-source="item.id">\u5220\u9664</button>
    </article>
  `
  };
  var app = null;
  window.PetrolSourceBatches = {
    render(items) {
      const target = document.getElementById("source-batches-list");
      if (!target || !createApp) return false;
      if (app) app.unmount();
      target.textContent = "";
      app = createApp(SourceBatches, { items: items || [] });
      app.mount(target);
      return true;
    }
  };
})();
