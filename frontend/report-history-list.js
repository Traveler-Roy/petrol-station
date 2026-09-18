const { createApp } = window.PetrolVue || {};

const ReportHistoryList = {
  props: ["model"],
  template: `
    <div v-if="!model.items.length" class="empty-state"><strong>暂无报表记录</strong><span>生成报表后将在这里按日期展示。</span></div>
    <article v-else v-for="item in model.items" :key="item.key" class="history-row"><div><strong>{{ item.filename }}</strong><span>{{ item.meta }}</span><small>{{ item.folder }}</small></div><div><button v-for="file in item.files" :key="file.filename" type="button" class="download-pill" :data-report-history-download="file.downloadUrl" :data-report-filename="file.filename" :data-report-type="file.reportType">{{ file.filename }}</button></div></article>
  `,
};

let app = null;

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
  },
};
