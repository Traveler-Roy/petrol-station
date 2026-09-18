var PetrolHistoryAttentionBundle = (() => {
  // frontend/history-attention.js
  var { createApp } = window.PetrolVue || {};
  var HistoryAttention = {
    data() {
      return { model: null };
    },
    methods: { render(model) {
      this.model = model || null;
    } },
    template: `<div v-if="model && model.empty" class="empty-state"><strong>\u6CA1\u6709\u5F85\u5904\u7406\u4E8B\u9879</strong><span>\u8BA2\u5355\u3001\u73ED\u62A5\u548C\u8865\u5145\u6570\u636E\u7684\u6838\u5BF9\u7ED3\u679C\u6B63\u5E38\u3002</span></div><article v-else v-for="item in (model && model.items) || []" :key="item.title + item.detail" class="history-attention-row"><strong>{{ item.title }}</strong><span>{{ item.detail }}</span></article>`
  };
  var mounted = false;
  var app = null;
  function mountHistoryAttention() {
    const mount = document.getElementById("history-attention-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(HistoryAttention).mount(mount);
    mounted = true;
  }
  window.PetrolHistoryAttention = { render(model) {
    mountHistoryAttention();
    if (app) app.render(model);
  } };
  mountHistoryAttention();
})();
