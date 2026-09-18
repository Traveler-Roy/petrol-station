var PetrolHistoryResultsBundle = (() => {
  // frontend/history-results.js
  var { createApp } = window.PetrolVue || {};
  var HistoryResults = {
    data() {
      return { model: null };
    },
    methods: { render(model) {
      this.model = model || null;
    } },
    template: `
    <div v-if="model && model.empty" class="empty-state"><strong>{{ model.empty.title }}</strong><span>{{ model.empty.note }}</span></div>
    <template v-else-if="model"><div class="panel-heading"><h2>\u4E1A\u52A1\u65E5 {{ model.businessDate }}</h2><span>\u5DF2\u4FDD\u5B58\u7684\u7ECF\u8425\u7ED3\u679C\u53EA\u8BFB\u5C55\u793A\uFF0C\u4E0D\u4F1A\u6539\u53D8\u4ECA\u65E5\u5DE5\u4F5C\u72B6\u6001\u3002</span></div><section class="kpi-strip history-kpi-strip"><div v-for="item in model.items" :key="item.label"><span>{{ item.label }}</span><strong>{{ item.value }}</strong></div></section></template>
  `
  };
  var mounted = false;
  var app = null;
  function mountHistoryResults() {
    const mount = document.getElementById("history-results-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(HistoryResults).mount(mount);
    mounted = true;
  }
  window.PetrolHistoryResults = { render(model) {
    mountHistoryResults();
    if (app) app.render(model);
  } };
  mountHistoryResults();
})();
