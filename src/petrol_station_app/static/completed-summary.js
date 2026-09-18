var PetrolCompletedSummaryBundle = (() => {
  // frontend/completed-summary.js
  var { createApp } = window.PetrolVue || {};
  var CompletedSummary = {
    data() {
      return { model: { date: "", completion: "\u62A5\u8868\u5DF2\u751F\u6210", confirmation: "\u73ED\u62A5\u6838\u5BF9\u5DF2\u786E\u8BA4", orderOnly: false } };
    },
    methods: { render(model) {
      this.model = model || this.model;
    } },
    template: `<header class="completed-header"><div><p>{{ model.date }}</p><h1>\u4ECA\u65E5\u5DE5\u4F5C\u5DF2\u5B8C\u6210</h1></div><div class="completed-status-stack"><span class="completion-mark">{{ model.completion }}</span><span class="completed-confirmation-status" role="status">{{ model.confirmation }}</span><button id="completed-upload-shift-report" class="text-button" type="button" :hidden="!model.orderOnly">\u8865\u4F20\u73ED\u62A5</button></div></header>`
  };
  var mounted = false;
  var app = null;
  function mountCompletedSummary() {
    const mount = document.getElementById("completed-summary-app");
    if (!mount || mounted || !createApp) return;
    app = createApp(CompletedSummary).mount(mount);
    mounted = true;
  }
  window.PetrolCompletedSummary = { render(model) {
    mountCompletedSummary();
    if (app) app.render(model);
  } };
  mountCompletedSummary();
})();
