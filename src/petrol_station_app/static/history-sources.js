var PetrolHistorySourcesBundle = (() => {
  // frontend/history-sources.js
  var { createApp } = window.PetrolVue || {};
  var HistorySources = {
    data() {
      return { model: null };
    },
    methods: { render(model) {
      this.model = model || null;
    } },
    template: `<div v-if="model && model.empty" class="empty-state"><strong>\u6CA1\u6709\u6765\u6E90\u6587\u4EF6\u8BB0\u5F55</strong><span>\u8BE5\u4E1A\u52A1\u65E5\u5C1A\u672A\u4FDD\u5B58\u53EF\u8FFD\u6EAF\u7684\u5BFC\u5165\u6279\u6B21\u3002</span></div><article v-else v-for="item in (model && model.items) || []" :key="item.id" class="history-source-row"><div><span class="kind-badge" :class="item.shift ? 'shift-report' : 'order'">{{ item.shift ? '\u73ED\u62A5' : '\u8BA2\u5355' }}</span><strong>{{ item.name }}</strong><span>{{ item.meta }}</span></div><button type="button" class="text-button danger" :data-history-delete-source="item.id">\u5220\u9664\u9519\u8BEF\u6587\u4EF6</button></article>`
  };
  var mounted = false;
  var app = null;
  function mountHistorySources() {
    const mount = document.getElementById("history-sources-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(HistorySources).mount(mount);
    mounted = true;
  }
  window.PetrolHistorySources = { render(model) {
    mountHistorySources();
    if (app) app.render(model);
  } };
  mountHistorySources();
})();
