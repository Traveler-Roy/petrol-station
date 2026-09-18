const { createApp } = window.PetrolVue || {};
const CompletedSummary = {
  data() { return { model: { date: "", completion: "报表已生成", confirmation: "班报核对已确认", orderOnly: false } }; },
  methods: { render(model) { this.model = model || this.model; } },
  template: `<header class="completed-header"><div><p>{{ model.date }}</p><h1>今日工作已完成</h1></div><div class="completed-status-stack"><span class="completion-mark">{{ model.completion }}</span><span class="completed-confirmation-status" role="status">{{ model.confirmation }}</span><button id="completed-upload-shift-report" class="text-button" type="button" :hidden="!model.orderOnly">补传班报</button></div></header>`,
};
let mounted = false;
let app = null;
function mountCompletedSummary() { const mount = document.getElementById("completed-summary-app"); if (!mount || mounted || !createApp) return; app = createApp(CompletedSummary).mount(mount); mounted = true; }
window.PetrolCompletedSummary = { render(model) { mountCompletedSummary(); if (app) app.render(model); } };
mountCompletedSummary();
