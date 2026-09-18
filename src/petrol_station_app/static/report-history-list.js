var PetrolReportHistoryListBundle = (() => {
  // frontend/report-history-list.js
  var { createApp } = window.PetrolVue || {};
  var ReportHistoryList = {
    props: ["model"],
    template: `
    <div v-if="!model.items.length" class="empty-state"><strong>\u6682\u65E0\u62A5\u8868\u8BB0\u5F55</strong><span>\u751F\u6210\u62A5\u8868\u540E\u5C06\u5728\u8FD9\u91CC\u6309\u65E5\u671F\u5C55\u793A\u3002</span></div>
    <article v-else v-for="item in model.items" :key="item.key" class="history-row"><div><strong>{{ item.filename }}</strong><span>{{ item.meta }}</span><small>{{ item.folder }}</small></div><div><button v-for="file in item.files" :key="file.filename" type="button" class="download-pill" :data-report-history-download="file.downloadUrl" :data-report-filename="file.filename" :data-report-type="file.reportType">{{ file.filename }}</button></div></article>
  `
  };
  var app = null;
  window.PetrolReportHistoryList = {
    render(model) {
      const target = document.getElementById("report-history");
      if (!target || !createApp) return false;
      if (app) app.unmount();
      target.textContent = "";
      target.className = model.items.length ? "history-list" : "history-list empty-state";
      const next = createApp(ReportHistoryList, { model });
      next.mount(target);
      app = next;
      return true;
    }
  };
})();
