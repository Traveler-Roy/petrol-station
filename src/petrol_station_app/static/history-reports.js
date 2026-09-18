var PetrolHistoryReportsBundle = (() => {
  // frontend/history-reports.js
  var { createApp } = window.PetrolVue || {};
  var HistoryReports = {
    data() {
      return { model: null };
    },
    methods: { render(model) {
      this.model = model || null;
    } },
    template: `<div v-if="model && model.empty" class="empty-state"><strong>{{ model.empty.title }}</strong><span>{{ model.empty.note }}</span></div><div v-else-if="model"><div v-for="item in model.files" :key="item.type" class="history-report-row"><strong>{{ item.label }}</strong><span>{{ item.filename }}</span><button type="button" class="text-button" :data-report-download="item.url" :data-report-filename="item.filename">\u4E0B\u8F7D</button></div></div>`
  };
  var mounted = false;
  var app = null;
  function mountHistoryReports() {
    const mount = document.getElementById("history-reports-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(HistoryReports).mount(mount);
    mounted = true;
  }
  window.PetrolHistoryReports = { render(model) {
    mountHistoryReports();
    if (app) app.render(model);
  } };
  mountHistoryReports();
})();
