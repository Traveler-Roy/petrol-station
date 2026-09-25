const { createApp } = window.PetrolVue || {};
const CompletedReportList = {
  data() { return { items: [] }; },
  methods: { render(items) { this.items = Array.isArray(items) ? items : []; } },
  template: `<div class="completed-report-list"><div v-for="item in items" :key="item.type" class="completed-report-row"><strong>{{ item.label }}</strong><span :title="item.filename">{{ item.filename }}</span></div></div>`,
};
let mounted = false;
let app = null;
function mountCompletedReportList() { const mount = document.getElementById("completed-report-list"); if (!mount || mounted || !createApp) return; app = createApp(CompletedReportList).mount(mount); mounted = true; }
window.PetrolCompletedReportList = { render(items) { mountCompletedReportList(); if (app) app.render(items); } };
mountCompletedReportList();
